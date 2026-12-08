"""Screen permission and legal-frame projection control.

Two simultaneous Q&A sessions (activity zones 甲 / 乙) share one projection.
The hint engine already *hands out* honest pages at two stations; this module
turns those real delivery records into frames the venue may actually show, and
adds the projection-specific gates the desk does not own:

* **Ticketing** (``TicketDesk``) registers a 提示单 (``HintSheet``) per zone and
  produces ordered ``DisplayChoice`` lists from the ticket's Q&A history
  (a ``Receipt``), the substitute material currently redeemable and the hint
  level promised at purchase (``promised_level``);
* **Projection control** (``ScreenController``) manages the current audience
  boundary (``AudienceScope``), host authorization (``HostRegistry`` /
  ``HostGrant``) and private-screen vacancies (``PrivateScreenPool`` /
  ``DeviceLease``);
* frames are selected **only from real pickup records** — station ledgers and
  receipts — never from invented pages (``Frame.from_station`` /
  ``Frame.from_receipt``);
* the privacy boundary (``PrivacyBoundary``) recombines a candidate frame with
  every viewer's own history.  If the frame plus that one person's history
  leaves only one distinct answer (谜底), the frame is forbidden at that
  audience boundary (``reveals_answer``);
* the controller executes ``publish`` / ``withdraw`` and serves party
  read-back (``party_readback``); every decision is appended to an audit log.

Two controlled axes are therefore deterministic:

* changing **only the available material** changes what the ticketing route
  really delivers (a different real frame enters the pool);
* changing **only the audience scope** changes which ordered candidate passes
  the boundary, so the emitted frame changes with the same material and pool.

Everything is offline and deterministic; the module imports only the existing
``hintdesk`` rules and the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .content import Library, World
from .engine import Engine, Step, content_of
from .receipts import Receipt
from .station import Station

# -- channels and lifecycle constants -------------------------------------- #
PUBLIC = "public"          # frame may be cast on the shared public screen
PRIVATE = "private"        # frame is the owner ticket's content, only on its device

PUBLIC_SCREEN = "public"
PRIVATE_SCREEN = "private"

ACTION_PUBLISH = "publish"
ACTION_WITHDRAW = "withdraw"
ACTION_READBACK = "readback"
ALL_ACTIONS = (ACTION_PUBLISH, ACTION_WITHDRAW, ACTION_READBACK)

EVENT_PUBLISHED = "published"
EVENT_WITHDRAWN = "withdrawn"
EVENT_DENIED = "denied"
EVENT_CONNECTED = "connected"
EVENT_READBACK = "readback"

# reviewable denial reasons (kept stable for callers/tests)
R_HOST_REQUIRED = "host_required"
R_HOST_UNKNOWN = "host_unknown"
R_HOST_NOT_AUTHORIZED = "host_not_authorized"
R_SCREEN_UNKNOWN = "unknown_screen"
R_DEVICE_UNKNOWN = "unknown_device"
R_DEVICE_UNPAIRED = "device_unpaired"
R_DEVICE_ZONE_MISMATCH = "device_zone_mismatch"
R_VIEWER_OUT_OF_SCOPE = "viewer_out_of_scope"
R_TICKET_ZONE_MISMATCH = "ticket_zone_mismatch"
R_NO_VACANCY = "no_vacancy"
R_DEVICE_NOT_CONNECTED = "device_not_connected"
R_OWNER_MISMATCH = "owner_ticket_mismatch"
R_CHANNEL_DENIED = "channel_denied"
R_BOUNDARY_REVEAL = "reveals_answer"
R_BOUNDARY_CONTRADICTION = "contradicts_history"
R_NO_LEGAL_FRAME = "no_legal_frame"
R_NOT_PARTY = "not_party"

# promise levels sold at the ticket counter: number of useful safe pickups owed
PROMISE_ONE_USEFUL = 1
PROMISE_TWO_PICKUPS = 2
PROMISE_LEVEL_ALIASES = {
    "1": 1, "one": 1, "one_useful": 1, "useful": 1, "一份": 1, "一级": 1,
    "2": 2, "two": 2, "two_pickups": 2, "double": 2, "两份": 2, "二级": 2,
}


def promise_level(value: int | str | None) -> int:
    """Normalise a purchased hint level to the number of useful hints owed."""
    if value is None:
        return PROMISE_ONE_USEFUL
    if isinstance(value, int):
        return value
    key = str(value).strip().casefold()
    if key in PROMISE_LEVEL_ALIASES:
        return PROMISE_LEVEL_ALIASES[key]
    if key.isdigit():
        return int(key)
    raise ValueError(f"unknown promised hint level {value!r}")


class ScreenError(Exception):
    """Base class for screen-control failures."""


class ScreenDenied(ScreenError):
    """An action is refused by a permission/boundary gate.

    ``reason`` is a stable reviewable code; ``outcome`` carries the structured
    ``PublishOutcome`` when the denial happened during selection/publish.
    """

    def __init__(self, reason: str, detail: str = "", *, outcome: "PublishOutcome | None" = None):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.outcome = outcome


# --------------------------------------------------------------------------- #
# frames -- the only thing a screen may actually show
# --------------------------------------------------------------------------- #
def content_give_map(lib: Library) -> dict[str, tuple[str, ...]]:
    """Map a page *content* digest to the statement keys it carries.

    Content identity is the hash of the sorted ``give`` keys, so pages that
    share content (e.g. a room page and its final page) carry exactly the same
    evidence and are interchangeable for the boundary math.
    """
    out: dict[str, tuple[str, ...]] = {}
    for page in lib.pages.values():
        out.setdefault(page.content_digest(), tuple(sorted(page.give)))
    return out


def _resolve_give(lib: Library, content: str, give: Sequence[str] | None) -> tuple[str, ...]:
    if give is not None:
        return tuple(sorted(give))
    return content_give_map(lib).get(content, ())


@dataclass(frozen=True)
class Frame:
    """One displayable picture, grounded in a record that was really handed out.

    The screen-facing payload (``display_payload``) carries only the picture
    identity and verbatim text; ticket/provenance stays in the audit ledger and
    party read-back, so a shared frame can never smuggle another group's ticket
    into the picture.
    """

    frame_id: str
    text: str
    content: str
    library: str
    puzzle_id: str = ""
    zone_id: str = ""
    sheet_id: str = ""
    source_ticket: str = ""
    source_wording: str = ""
    source_status: str = ""
    reason: str = ""
    channel: str = PUBLIC
    promised_level: int = PROMISE_ONE_USEFUL
    give: tuple[str, ...] = ()
    page_id: str | None = None

    # -- construction from real records ------------------------------------
    @staticmethod
    def from_step(
        lib: Library,
        step: Step,
        *,
        frame_id: str | None = None,
        zone_id: str = "",
        sheet_id: str = "",
        source_ticket: str = "",
        channel: str = PUBLIC,
        promised_level: int = PROMISE_ONE_USEFUL,
        page_id: str | None = None,
    ) -> "Frame":
        if not step.delivered:
            raise ScreenError("cannot build a frame from a step that delivered nothing")
        delivered = step.delivered[0]
        pid = page_id
        give = ()
        if pid is not None and pid in lib.pages:
            give = tuple(sorted(lib.pages[pid].give))
        else:
            cmap = content_give_map(lib)
            give = cmap.get(delivered.content, ())
            if pid is None:
                for candidate, page in lib.pages.items():
                    if page.content_digest() == delivered.content:
                        pid = candidate
                        break
        fid = frame_id or Frame.derive_id(delivered.content, source_ticket, step.wording, step.status)
        return Frame(
            frame_id=fid, text=delivered.text, content=delivered.content,
            library=lib.digest, puzzle_id=lib.puzzle_id, zone_id=zone_id,
            sheet_id=sheet_id, source_ticket=source_ticket,
            source_wording=step.wording, source_status=step.status, reason=step.reason,
            channel=channel, promised_level=promise_level(promised_level),
            give=give, page_id=pid,
        )

    @staticmethod
    def from_record(
        lib: Library,
        record: Mapping[str, Any],
        *,
        frame_id: str | None = None,
        zone_id: str = "",
        sheet_id: str = "",
        channel: str = PUBLIC,
        promised_level: int = PROMISE_ONE_USEFUL,
    ) -> "Frame":
        """Build a frame from a station hand-over ledger entry.

        Ledger entries look like
        ``{"ticket", "wording", "status", "delivered": [{"content", "text"}]}``
        -- exactly the records ``Station.handed_over`` returns.
        """
        delivered_list = record.get("delivered") or ()
        if not delivered_list:
            raise ScreenError("ledger record carries no delivered page")
        d = delivered_list[0]
        content = d["content"]
        text = d.get("text", "")
        ticket = str(record.get("ticket", ""))
        wording = str(record.get("wording", ""))
        status = str(record.get("status", ""))
        give = content_give_map(lib).get(content, ())
        pid = None
        for candidate, page in lib.pages.items():
            if page.content_digest() == content:
                pid = candidate
                break
        fid = frame_id or Frame.derive_id(content, ticket, wording, status)
        return Frame(
            frame_id=fid, text=text, content=content, library=lib.digest,
            puzzle_id=lib.puzzle_id, zone_id=zone_id or str(record.get("zone_id", "")),
            sheet_id=sheet_id, source_ticket=ticket, source_wording=wording,
            source_status=status, reason=str(record.get("reason", "")),
            channel=channel, promised_level=promise_level(promised_level),
            give=give, page_id=pid,
        )

    @staticmethod
    def derive_id(content: str, ticket: str, wording: str, status: str) -> str:
        from .util import digest
        return "F-" + digest({"c": content, "t": ticket, "w": wording, "s": status})[:12]

    # -- views --------------------------------------------------------------
    def display_payload(self) -> dict[str, Any]:
        """What the projected picture itself contains (no ticket identity)."""
        return {"frame_id": self.frame_id, "text": self.text}

    def to_record(self) -> dict[str, Any]:
        """Full provenance for the audit log and the party's read-back."""
        return {
            "frame_id": self.frame_id,
            "text": self.text,
            "content": self.content,
            "library": self.library,
            "puzzle_id": self.puzzle_id,
            "zone_id": self.zone_id,
            "sheet_id": self.sheet_id,
            "source_ticket": self.source_ticket,
            "source_wording": self.source_wording,
            "source_status": self.source_status,
            "reason": self.reason,
            "channel": self.channel,
            "promised_level": self.promised_level,
            "page_id": self.page_id,
        }


ScreenFrame = Frame


# --------------------------------------------------------------------------- #
# hint sheets and ticket promises
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class HintSheet:
    """A registered 提示单 for one activity zone (甲 or 乙)."""

    sheet_id: str
    zone_id: str
    title: str
    library: str
    promised_level: int = PROMISE_ONE_USEFUL
    channel: str = PUBLIC
    question_wording: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet_id": self.sheet_id, "zone_id": self.zone_id, "title": self.title,
            "library": self.library, "promised_level": self.promised_level,
            "channel": self.channel, "question_wording": self.question_wording,
            "note": self.note,
        }


CueSheet = HintSheet


@dataclass(frozen=True)
class DisplayChoice:
    """One displayable option the ticketing desk produced for a ticket.

    Accounting is recomputed by the shared engine and never taken from a label:
    ``useful`` means the record strictly shrinks the distinct-answer set and
    ``safe`` means at least two answers survive.
    """

    choice_id: str
    frame: Frame
    promised_level: int = PROMISE_ONE_USEFUL
    useful: bool = False
    safe: bool = True
    survivors_before: int = 0
    survivors_after: int = 0
    eliminated: tuple[tuple[str, ...], ...] = ()
    rank: int = 0
    kind: str = "primary"          # primary | substitute | alternative
    substitute_of: str = ""        # content/page the rule replaced
    available: bool = True
    reason: str = ""

    @property
    def frame_id(self) -> str:
        return self.frame.frame_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "choice_id": self.choice_id,
            "frame": self.frame.to_record(),
            "promised_level": self.promised_level,
            "useful": self.useful,
            "safe": self.safe,
            "survivors_before": self.survivors_before,
            "survivors_after": self.survivors_after,
            "eliminated": [list(a) for a in self.eliminated],
            "rank": self.rank,
            "kind": self.kind,
            "substitute_of": self.substitute_of,
            "available": self.available,
            "reason": self.reason,
        }


FrameChoice = DisplayChoice


# --------------------------------------------------------------------------- #
# audience boundary
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Viewer:
    """One person at the boundary, carrying their own Q&A history."""

    viewer_id: str
    zone_id: str = ""
    ticket_id: str = ""
    receipt: Receipt | None = None
    device_id: str = ""
    label: str = ""
    material: tuple[str, ...] | None = None   # material ledger the history was issued under

    @property
    def transcript(self) -> tuple[Step, ...]:
        return self.receipt.transcript if self.receipt is not None else ()


@dataclass(frozen=True)
class AudienceScope:
    """The current audience boundary of a screen: the exact set of people the
    picture is addressed to.  Scopes are frozen and comparable, so changing only
    the scope is a clean, observable experiment."""

    scope_id: str
    viewers: tuple[Viewer, ...] = ()

    @classmethod
    def of(cls, *viewers: Viewer, scope_id: str = "scope") -> "AudienceScope":
        return cls(scope_id, tuple(viewers))

    @classmethod
    def single(cls, viewer: Viewer, scope_id: str | None = None) -> "AudienceScope":
        return cls(scope_id or f"scope-{viewer.viewer_id}", (viewer,))

    def __len__(self) -> int:
        return len(self.viewers)

    def __iter__(self):
        return iter(self.viewers)

    def ids(self) -> tuple[str, ...]:
        return tuple(v.viewer_id for v in self.viewers)

    def ticket_ids(self) -> tuple[str, ...]:
        return tuple(v.ticket_id for v in self.viewers if v.ticket_id)

    def get(self, viewer_id: str) -> Viewer | None:
        for v in self.viewers:
            if v.viewer_id == viewer_id:
                return v
        return None

    def contains(self, viewer_id: str) -> bool:
        return self.get(viewer_id) is not None

    def with_viewer(self, viewer: Viewer) -> "AudienceScope":
        viewers = tuple(v for v in self.viewers if v.viewer_id != viewer.viewer_id) + (viewer,)
        return AudienceScope(self.scope_id, viewers)

    def without(self, viewer_id: str) -> "AudienceScope":
        return AudienceScope(
            self.scope_id, tuple(v for v in self.viewers if v.viewer_id != viewer_id))

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope_id": self.scope_id,
            "viewers": [
                {"viewer_id": v.viewer_id, "zone_id": v.zone_id,
                 "ticket_id": v.ticket_id, "device_id": v.device_id,
                 "history_steps": len(v.transcript)}
                for v in self.viewers
            ],
        }


Audience = AudienceScope


@dataclass(frozen=True)
class ViewerVerdict:
    viewer_id: str
    ticket_id: str
    library: str
    history_answers: int
    combined_answers: int
    allowed: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "viewer_id": self.viewer_id, "ticket_id": self.ticket_id,
            "library": self.library, "history_answers": self.history_answers,
            "combined_answers": self.combined_answers, "allowed": self.allowed,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class BoundaryVerdict:
    frame_id: str
    allowed: bool
    viewer_verdicts: tuple[ViewerVerdict, ...]
    reason: str = ""

    @property
    def blocked_viewers(self) -> tuple[str, ...]:
        return tuple(v.viewer_id for v in self.viewer_verdicts if not v.allowed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "frame_id": self.frame_id, "allowed": self.allowed, "reason": self.reason,
            "blocked_viewers": list(self.blocked_viewers),
            "viewers": [v.to_dict() for v in self.viewer_verdicts],
        }


class PrivacyBoundary:
    """The candidate-accounting gate for projected frames.

    For each viewer whose history belongs to the frame's library, the viewer's
    surviving worlds (their receipt replayed) are intersected with the
    statements the frame carries.  One distinct answer left means the picture
    plus that person's history solves the puzzle -- the frame is forbidden at
    this boundary.  The frame alone must also never leave a single answer.
    """

    def __init__(self, libraries: Mapping[str, Library] | None = None,
                 *, materials: Mapping[str, Iterable[str]] | None = None):
        self._libs: dict[str, Library] = {}
        self._by_puzzle: dict[str, Library] = {}
        self._materials: dict[str, frozenset[str]] = {}
        if libraries:
            for lib in libraries.values():
                self.register(lib)
        if materials:
            for digest, mat in materials.items():
                self._materials[digest] = frozenset(mat)

    def register(self, lib: Library, material: Iterable[str] | None = None) -> "PrivacyBoundary":
        self._libs[lib.digest] = lib
        self._by_puzzle[lib.puzzle_id] = lib
        if material is not None:
            self._materials[lib.digest] = frozenset(material)
        return self

    def library(self, ref: str) -> Library | None:
        return self._libs.get(ref) or self._by_puzzle.get(ref)

    # -- the combination ---------------------------------------------------
    def history_worlds(self, lib: Library, viewer: Viewer) -> tuple[World, ...]:
        transcript = viewer.transcript
        ledger = viewer.material if viewer.material is not None else self._materials.get(lib.digest)
        engine = Engine(lib, material=ledger)
        worlds = engine.residual(transcript)
        if worlds or not transcript:
            return worlds
        # Ledger drift (material recalled after the record was issued) must not
        # erase a real past delivery: fall back to the evidence the record
        # itself carried -- every page actually handed over stays true.
        worlds = tuple(lib.worlds())
        for step in transcript:
            for d in step.delivered:
                give = content_give_map(lib).get(d.content, ())
                worlds = tuple(w for w in worlds if lib.give_true_for(give, w))
        return worlds

    def combined_answers(self, frame: Frame, viewer: Viewer) -> set[tuple[str, ...]] | None:
        """Distinct answers after joining the viewer's history with the frame.

        Returns ``None`` when the viewer's history belongs to another library
        (the two puzzles' answer spaces do not combine).
        """
        combined, _history_count = self.combine(frame, viewer)
        return combined

    def combine(self, frame: Frame, viewer: Viewer) -> tuple[set[tuple[str, ...]] | None, int]:
        """Like :meth:`combined_answers`, also reporting the history's count."""
        lib = self.library(frame.library)
        if lib is None:
            raise ScreenError(f"boundary has no library {frame.library!r} for frame {frame.frame_id}")
        if viewer.receipt is not None and viewer.receipt.library != frame.library:
            return None, 0
        if viewer.receipt is None:
            worlds = tuple(lib.worlds())
            history_count = len(lib.distinct_answers(worlds))
        else:
            worlds = self.history_worlds(lib, viewer)
            history_count = len({lib.answer_of(w) for w in worlds})
        kept = tuple(w for w in worlds if lib.give_true_for(frame.give, w))
        return {lib.answer_of(w) for w in kept}, history_count

    def check(self, frame: Frame, scope: AudienceScope) -> BoundaryVerdict:
        verdicts: list[ViewerVerdict] = []
        overall = ""
        for viewer in scope.viewers:
            combined, history_count = self.combine(frame, viewer)
            if combined is None:
                verdicts.append(ViewerVerdict(
                    viewer.viewer_id, viewer.ticket_id, frame.library,
                    history_answers=0, combined_answers=0, allowed=True,
                    reason="other_library"))
                continue
            n = len(combined)
            if n == 0:
                allowed, reason = False, R_BOUNDARY_CONTRADICTION
            elif n == 1:
                allowed, reason = False, R_BOUNDARY_REVEAL
            else:
                allowed, reason = True, "safe"
            if not allowed and not overall:
                overall = reason
            verdicts.append(ViewerVerdict(
                viewer.viewer_id, viewer.ticket_id, frame.library,
                history_answers=history_count, combined_answers=n,
                allowed=allowed, reason=reason))
        # Even with an empty scope, a frame that alone names the answer is not
        # a legal hint picture under the house promise.
        if not scope.viewers:
            lib = self.library(frame.library)
            if lib is not None:
                n = len({lib.answer_of(w) for w in lib.worlds()
                         if lib.give_true_for(frame.give, w)})
                if n < 2:
                    return BoundaryVerdict(frame.frame_id, False, (),
                                          R_BOUNDARY_REVEAL if n == 1
                                          else R_BOUNDARY_CONTRADICTION)
        allowed = all(v.allowed for v in verdicts)
        return BoundaryVerdict(frame.frame_id, allowed, tuple(verdicts),
                               "" if allowed else overall or R_BOUNDARY_REVEAL)

    def allows(self, frame: Frame, scope: AudienceScope) -> bool:
        return self.check(frame, scope).allowed


AudienceBoundary = PrivacyBoundary
BoundaryGuard = PrivacyBoundary


def choose_legal_frame(
    candidates: Iterable[Frame | DisplayChoice],
    scope: AudienceScope,
    boundary: PrivacyBoundary | None = None,
) -> tuple[Frame | None, list[dict[str, Any]], BoundaryVerdict | None]:
    """Pure selection: walk candidates in preference order and return the first
    frame the audience boundary allows, with a per-candidate review report."""
    boundary = boundary or PrivacyBoundary()
    report: list[dict[str, Any]] = []
    for item in candidates:
        frame = item.frame if isinstance(item, DisplayChoice) else item
        verdict = boundary.check(frame, scope)
        report.append({"frame_id": frame.frame_id, "text": frame.text,
                       "allowed": verdict.allowed, "reason": verdict.reason,
                       "boundary": verdict.to_dict()})
        if verdict.allowed:
            return frame, report, verdict
    return None, report, None


# --------------------------------------------------------------------------- #
# host authorization
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class HostGrant:
    """A host's authorization to act on given zones/screens/actions.

    Empty ``zones``/``screens`` mean "all"; the grant is the only thing the
    controller checks -- a host id alone is not authority.
    """

    host_id: str
    name: str = ""
    grant_id: str = ""
    zones: frozenset[str] = frozenset()
    screens: frozenset[str] = frozenset()
    actions: frozenset[str] = frozenset(ALL_ACTIONS)

    def allows(self, action: str, screen_id: str = "", zone_id: str = "") -> bool:
        if action not in self.actions:
            return False
        if self.screens and screen_id and screen_id not in self.screens:
            return False
        if self.zones and zone_id and zone_id not in self.zones:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {"host_id": self.host_id, "name": self.name, "grant_id": self.grant_id,
                "zones": sorted(self.zones), "screens": sorted(self.screens),
                "actions": sorted(self.actions)}


HostAuthorization = HostGrant


class HostRegistry:
    """Registers hosts and issues/retains their grants."""

    def __init__(self) -> None:
        self._names: dict[str, str] = {}
        self._grants: dict[str, list[HostGrant]] = {}
        self._grant_seq = 0

    def register(self, host_id: str, name: str = "") -> "HostRegistry":
        self._names[host_id] = name or host_id
        self._grants.setdefault(host_id, [])
        return self

    def authorize(
        self,
        host_id: str,
        *,
        name: str = "",
        zones: Iterable[str] = (),
        screens: Iterable[str] = (),
        actions: Iterable[str] = ALL_ACTIONS,
        grant_id: str | None = None,
    ) -> HostGrant:
        self.register(host_id, name)
        self._grant_seq += 1
        grant = HostGrant(
            host_id=host_id, name=name or self._names.get(host_id, host_id),
            grant_id=grant_id or f"GRANT-{self._grant_seq:03d}",
            zones=frozenset(zones), screens=frozenset(screens),
            actions=frozenset(actions),
        )
        self._grants[host_id].append(grant)
        return grant

    def grants(self, host_id: str) -> tuple[HostGrant, ...]:
        return tuple(self._grants.get(host_id, ()))

    def latest(self, host_id: str) -> HostGrant | None:
        gs = self._grants.get(host_id)
        return gs[-1] if gs else None

    def require(self, host_id: str) -> HostGrant:
        grant = self.latest(host_id)
        if grant is None:
            raise ScreenDenied(R_HOST_UNKNOWN, f"host {host_id!r} has no authorization grant")
        return grant

    def check(self, grant: HostGrant | None, action: str, screen: "Screen") -> None:
        if grant is None:
            raise ScreenDenied(R_HOST_REQUIRED, "a host grant is required to act on the screen")
        if not grant.allows(action, screen.screen_id, screen.zone_id):
            raise ScreenDenied(
                R_HOST_NOT_AUTHORIZED,
                f"host {grant.host_id!r} may not {action} on screen {screen.screen_id!r} "
                f"(zones={sorted(grant.zones)}, screens={sorted(grant.screens)})")


HostAuthority = HostRegistry


# --------------------------------------------------------------------------- #
# private screens / independent devices and their vacancies
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Device:
    device_id: str
    zone_id: str
    label: str = ""
    capacity: int = 1
    paired: bool = True
    kind: str = PRIVATE_SCREEN


PrivateDevice = Device


@dataclass
class DeviceLease:
    slot_id: str
    device_id: str
    zone_id: str
    viewer_id: str
    ticket_id: str
    active: bool = True
    seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"slot_id": self.slot_id, "device_id": self.device_id,
                "zone_id": self.zone_id, "viewer_id": self.viewer_id,
                "ticket_id": self.ticket_id, "active": self.active}


class PrivateScreenPool:
    """Enrolled independent (private) screens and their free slots.

    A newly connected device is validated before a slot is granted: it must be
    enrolled and paired, belong to the viewer's zone, and the viewer must be in
    the current audience scope.  Capacity is counted per device.
    """

    def __init__(self) -> None:
        self.devices: dict[str, Device] = {}
        self._leases: dict[str, list[DeviceLease]] = {}
        self._slot_seq = 0

    def register_device(
        self,
        device_id: str,
        zone_id: str,
        *,
        label: str = "",
        capacity: int = 1,
        paired: bool = True,
    ) -> Device:
        if capacity < 1:
            raise ScreenError("device capacity must be at least 1")
        device = Device(device_id, zone_id, label or device_id, capacity, paired)
        self.devices[device_id] = device
        self._leases.setdefault(device_id, [])
        return device

    enroll = register_device

    def get(self, device_id: str) -> Device:
        try:
            return self.devices[device_id]
        except KeyError as exc:
            raise ScreenDenied(R_DEVICE_UNKNOWN, f"device {device_id!r} is not enrolled") from exc

    def active_leases(self, device_id: str) -> list[DeviceLease]:
        return [l for l in self._leases.get(device_id, ()) if l.active]

    def active_lease(self, device_id: str) -> DeviceLease | None:
        leases = self.active_leases(device_id)
        return leases[0] if leases else None

    def vacancies(self, device_id: str) -> int:
        device = self.get(device_id)
        return max(0, device.capacity - len(self.active_leases(device_id)))

    def connect(
        self,
        device_id: str,
        viewer: Viewer,
        scope: AudienceScope | None = None,
        *,
        ticket_zone: str = "",
    ) -> DeviceLease:
        """Validate a connecting device + audience boundary and occupy a slot."""
        device = self.get(device_id)
        if not device.paired:
            raise ScreenDenied(R_DEVICE_UNPAIRED, f"device {device_id!r} is not paired")
        if device.zone_id and viewer.zone_id and device.zone_id != viewer.zone_id:
            raise ScreenDenied(
                R_DEVICE_ZONE_MISMATCH,
                f"device {device_id!r} is in zone {device.zone_id!r} but viewer "
                f"{viewer.viewer_id!r} is in zone {viewer.zone_id!r}")
        if ticket_zone and device.zone_id and ticket_zone != device.zone_id:
            raise ScreenDenied(R_TICKET_ZONE_MISMATCH,
                               f"ticket zone {ticket_zone!r} != device zone {device.zone_id!r}")
        if scope is not None and not scope.contains(viewer.viewer_id):
            raise ScreenDenied(R_VIEWER_OUT_OF_SCOPE,
                               f"viewer {viewer.viewer_id!r} is outside audience scope "
                               f"{scope.scope_id!r}")
        if self.vacancies(device_id) <= 0:
            raise ScreenDenied(R_NO_VACANCY,
                               f"private screen {device_id!r} has no free slot")
        self._slot_seq += 1
        lease = DeviceLease(
            slot_id=f"SLOT-{self._slot_seq:03d}", device_id=device_id,
            zone_id=device.zone_id, viewer_id=viewer.viewer_id,
            ticket_id=viewer.ticket_id, seq=self._slot_seq)
        self._leases.setdefault(device_id, []).append(lease)
        return lease

    def release(self, device_id: str | None = None, slot_id: str | None = None) -> DeviceLease | None:
        for dev_id, leases in self._leases.items():
            for lease in leases:
                if not lease.active:
                    continue
                if (device_id is None or lease.device_id == device_id) and \
                        (slot_id is None or lease.slot_id == slot_id):
                    lease.active = False
                    return lease
        return None


DeviceRegistry = PrivateScreenPool


# --------------------------------------------------------------------------- #
# screens, events and outcomes
# --------------------------------------------------------------------------- #
@dataclass
class Screen:
    screen_id: str
    kind: str = PUBLIC_SCREEN
    zone_id: str = ""
    label: str = ""
    device_id: str = ""
    current: Frame | None = None

    @property
    def is_public(self) -> bool:
        return self.kind == PUBLIC_SCREEN


@dataclass(frozen=True)
class ScreenEvent:
    seq: int
    tick: int
    action: str
    screen_id: str
    ok: bool
    frame_id: str | None = None
    host_id: str = ""
    scope_id: str = ""
    reason: str = ""
    detail: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq, "tick": self.tick, "action": self.action,
            "screen_id": self.screen_id, "ok": self.ok, "frame_id": self.frame_id,
            "host_id": self.host_id, "scope_id": self.scope_id,
            "reason": self.reason, "detail": dict(self.detail),
        }


@dataclass
class PublishOutcome:
    ok: bool
    action: str
    screen_id: str
    frame: Frame | None = None
    index: int = -1
    reason: str = ""
    verdict: BoundaryVerdict | None = None
    rejected: tuple[dict[str, Any], ...] = ()
    event: ScreenEvent | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "action": self.action, "screen_id": self.screen_id,
            "frame": self.frame.to_record() if self.frame else None,
            "index": self.index, "reason": self.reason,
            "verdict": self.verdict.to_dict() if self.verdict else None,
            "rejected": list(self.rejected),
            "event": self.event.to_dict() if self.event else None,
        }


@dataclass(frozen=True)
class PartyReadback:
    ticket_id: str
    frames: tuple[Frame, ...]
    events: tuple[ScreenEvent, ...]
    records: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "records": list(self.records),
            "frames": [f.to_record() for f in self.frames],
            "screen_events": [e.to_dict() for e in self.events],
        }


class ScreenController:
    """Owns screens, the frame pool from real records, the current audience
    scope and the audit trail; executes publish/withdraw/read-back."""

    def __init__(
        self,
        boundary: PrivacyBoundary | None = None,
        hosts: HostRegistry | None = None,
        devices: PrivateScreenPool | None = None,
    ) -> None:
        self.boundary = boundary or PrivacyBoundary()
        self.hosts = hosts or HostRegistry()
        self.devices = devices or PrivateScreenPool()
        self.screens: dict[str, Screen] = {}
        self.frames: list[Frame] = []
        self._frame_index: dict[str, Frame] = {}
        self.events: list[ScreenEvent] = []
        self.scope: AudienceScope | None = None
        self._seq = 0
        self._tick = 0

    # -- setup --------------------------------------------------------------
    def register_library(self, lib: Library, material: Iterable[str] | None = None) -> "ScreenController":
        self.boundary.register(lib, material)
        return self

    def register_screen(
        self,
        screen_id: str,
        kind: str = PUBLIC_SCREEN,
        *,
        zone_id: str = "",
        label: str = "",
        device_id: str = "",
    ) -> Screen:
        if screen_id in self.screens:
            raise ScreenError(f"screen {screen_id!r} already registered")
        screen = Screen(screen_id, kind, zone_id, label or screen_id, device_id)
        self.screens[screen_id] = screen
        return screen

    def get_screen(self, screen_id: str) -> Screen:
        try:
            return self.screens[screen_id]
        except KeyError as exc:
            raise ScreenDenied(R_SCREEN_UNKNOWN, f"no screen {screen_id!r}") from exc

    def authorize_host(self, host_id: str, **kwargs: Any) -> HostGrant:
        return self.hosts.authorize(host_id, **kwargs)

    def set_audience(self, scope: AudienceScope) -> AudienceScope:
        self.scope = scope
        return scope

    def current_scope(self) -> AudienceScope:
        return self.scope or AudienceScope("empty", ())

    # -- frame pool from real records --------------------------------------
    def add_frame(self, frame: Frame) -> Frame:
        existing = self._frame_index.get(frame.frame_id)
        if existing is not None:
            return existing
        self.frames.append(frame)
        self._frame_index[frame.frame_id] = frame
        return frame

    def frames_for(self, screen: Screen) -> list[Frame]:
        if screen.is_public:
            return [f for f in self.frames if f.channel == PUBLIC]
        return [f for f in self.frames if f.channel == PRIVATE]

    def ingest_station(
        self,
        station: Station,
        lib: Library,
        *,
        zone_id: str = "",
        sheet_id: str = "",
        channel: str = PUBLIC,
        promised_level: int = PROMISE_ONE_USEFUL,
    ) -> list[Frame]:
        """Pull every page the station physically handed out (its ledger) into
        the legal frame pool.  These are real 领用记录, not library pages."""
        frames: list[Frame] = []
        for entry in station.handed_over():
            frame = Frame.from_record(
                lib, entry, zone_id=zone_id, sheet_id=sheet_id,
                channel=channel, promised_level=promised_level)
            frames.append(self.add_frame(frame))
        self.register_library(lib)
        return frames

    def ingest_receipt(
        self,
        receipt: Receipt,
        lib: Library,
        *,
        zone_id: str = "",
        sheet_id: str = "",
        channel: str = PUBLIC,
        promised_level: int = PROMISE_ONE_USEFUL,
    ) -> list[Frame]:
        """Pull the delivered pages recorded on a carried receipt."""
        frames: list[Frame] = []
        for page in receipt.delivered_pages():
            record = {"ticket": receipt.ticket, "wording": page["wording"],
                      "status": page["status"],
                      "delivered": [{"content": page["content"], "text": page["text"]}]}
            frame = Frame.from_record(
                lib, record, zone_id=zone_id, sheet_id=sheet_id,
                channel=channel, promised_level=promised_level)
            frames.append(self.add_frame(frame))
        self.register_library(lib)
        return frames

    # -- audit --------------------------------------------------------------
    def _emit(
        self,
        action: str,
        screen: Screen,
        ok: bool,
        *,
        frame: Frame | None = None,
        host: HostGrant | None = None,
        scope: AudienceScope | None = None,
        reason: str = "",
        detail: Mapping[str, Any] | None = None,
    ) -> ScreenEvent:
        self._seq += 1
        self._tick += 1
        event = ScreenEvent(
            seq=self._seq, tick=self._tick, action=action, screen_id=screen.screen_id,
            ok=ok, frame_id=frame.frame_id if frame else None,
            host_id=host.host_id if host else "",
            scope_id=(scope or self.scope).scope_id if (scope or self.scope) else "",
            reason=reason, detail=dict(detail or {}))
        self.events.append(event)
        return event

    def audit(self, screen_id: str | None = None) -> list[dict[str, Any]]:
        events = self.events
        if screen_id is not None:
            events = [e for e in events if e.screen_id == screen_id]
        return [e.to_dict() for e in events]

    def screen_view(self, screen_id: str) -> dict[str, Any]:
        """The live picture the host/audience sees right now."""
        screen = self.get_screen(screen_id)
        return {
            "screen_id": screen.screen_id, "kind": screen.kind,
            "zone_id": screen.zone_id, "label": screen.label,
            "showing": screen.current.display_payload() if screen.current else None,
        }

    def current_frame(self, screen_id: str) -> Frame | None:
        """The frame currently on a screen (``None`` when blank/withdrawn)."""
        return self.get_screen(screen_id).current

    # -- gate resolution ----------------------------------------------------
    def _resolve_host(self, host: HostGrant | str | None) -> HostGrant | None:
        if host is None:
            return None
        if isinstance(host, HostGrant):
            return host
        return self.hosts.require(host)

    def _gate(
        self,
        screen: Screen,
        frame: Frame,
        host: HostGrant | None,
        scope: AudienceScope,
    ) -> tuple[bool, str, BoundaryVerdict | None]:
        """All non-boundary gates plus the privacy boundary.  Returns
        (ok, reason, verdict); never raises for a frame-level refusal."""
        self.hosts.check(host, ACTION_PUBLISH, screen)  # raises on bad auth
        # channel / screen kind
        if screen.is_public and frame.channel != PUBLIC:
            return False, R_CHANNEL_DENIED, None
        if not screen.is_public:
            if frame.channel != PRIVATE:
                return False, R_CHANNEL_DENIED, None
            lease = self.devices.active_lease(screen.device_id) if screen.device_id else None
            if lease is None:
                return False, R_DEVICE_NOT_CONNECTED, None
            if frame.source_ticket and lease.ticket_id and \
                    frame.source_ticket != lease.ticket_id:
                return False, R_OWNER_MISMATCH, None
            if screen.zone_id and frame.zone_id and frame.zone_id != screen.zone_id:
                return False, R_DEVICE_ZONE_MISMATCH, None
            if scope is not None and lease.viewer_id not in scope.ids():
                return False, R_VIEWER_OUT_OF_SCOPE, None
        verdict = self.boundary.check(frame, scope)
        if not verdict.allowed:
            return False, verdict.reason or R_BOUNDARY_REVEAL, verdict
        return True, "", verdict

    def _deny_outcome(
        self,
        screen: Screen,
        frame: Frame | None,
        host: HostGrant | None,
        scope: AudienceScope,
        reason: str,
        verdict: BoundaryVerdict | None,
        rejected: tuple[dict[str, Any], ...] = (),
    ) -> PublishOutcome:
        event = self._emit(ACTION_PUBLISH, screen, False, frame=frame, host=host,
                          scope=scope, reason=reason,
                          detail={"verdict": verdict.to_dict() if verdict else None,
                                  "rejected": list(rejected)})
        return PublishOutcome(False, ACTION_PUBLISH, screen.screen_id, frame,
                             reason=reason, verdict=verdict, rejected=rejected, event=event)

    def _commit(self, screen: Screen, frame: Frame, host: HostGrant | None,
                scope: AudienceScope, verdict: BoundaryVerdict, index: int = 0,
                rejected: tuple[dict[str, Any], ...] = ()) -> PublishOutcome:
        screen.current = frame
        event = self._emit(ACTION_PUBLISH, screen, True, frame=frame, host=host,
                          scope=scope, detail={"boundary": verdict.to_dict()})
        return PublishOutcome(True, ACTION_PUBLISH, screen.screen_id, frame, index=index,
                             verdict=verdict, rejected=rejected, event=event)

    # -- publish / select ---------------------------------------------------
    def publish(
        self,
        screen_id: str,
        frame: Frame | DisplayChoice,
        *,
        host: HostGrant | str | None = None,
        scope: AudienceScope | None = None,
        strict: bool = True,
    ) -> PublishOutcome:
        """Publish one specific frame after every gate.

        In ``strict`` mode (default) a denial raises ``ScreenDenied``; with
        ``strict=False`` the structured :class:`PublishOutcome` is returned.
        """
        screen = self.get_screen(screen_id)
        scope = scope or self.scope or AudienceScope("empty", ())
        grant = self._resolve_host(host)
        frame = frame.frame if isinstance(frame, DisplayChoice) else frame
        try:
            ok, reason, verdict = self._gate(screen, frame, grant, scope)
        except ScreenDenied as exc:
            outcome = self._deny_outcome(screen, frame, grant, scope, exc.reason, None)
            exc.outcome = outcome
            if strict:
                raise
            return outcome
        if not ok:
            outcome = self._deny_outcome(screen, frame, grant, scope, reason, verdict)
            if strict:
                raise ScreenDenied(reason, f"frame {frame.frame_id} not publishable",
                                   outcome=outcome)
            return outcome
        return self._commit(screen, frame, grant, scope, verdict)

    def select(
        self,
        screen_id: str,
        candidates: Iterable[Frame | DisplayChoice] | None = None,
        *,
        host: HostGrant | str | None = None,
        scope: AudienceScope | None = None,
        strict: bool = True,
    ) -> PublishOutcome:
        """Walk an ordered ticketing choice list and publish the first legal
        frame (auth failures still raise immediately).

        When ``candidates`` is omitted the controller walks the frames ingested
        from real records that are eligible for this screen's channel, in
        ingestion order -- the "pick a legal picture from the hand-over
        records" operation.
        """
        screen = self.get_screen(screen_id)
        scope = scope or self.scope or AudienceScope("empty", ())
        grant = self._resolve_host(host)
        items = list(candidates) if candidates is not None else self.frames_for(screen)
        rejected: list[dict[str, Any]] = []
        for index, item in enumerate(items):
            frame = item.frame if isinstance(item, DisplayChoice) else item
            try:
                ok, reason, verdict = self._gate(screen, frame, grant, scope)
            except ScreenDenied as exc:
                outcome = self._deny_outcome(screen, frame, grant, scope, exc.reason)
                if strict:
                    raise
                return outcome
            if ok:
                return self._commit(screen, frame, grant, scope, verdict, index,
                                    tuple(rejected))
            rejected.append({"index": index, "frame_id": frame.frame_id,
                             "text": frame.text, "reason": reason,
                             "boundary": verdict.to_dict() if verdict else None})
        outcome = self._deny_outcome(screen, None, grant, scope, R_NO_LEGAL_FRAME, None,
                                      tuple(rejected))
        if strict:
            raise ScreenDenied(R_NO_LEGAL_FRAME,
                               f"no candidate is legal on {screen_id!r} for scope "
                               f"{scope.scope_id!r}", outcome=outcome)
        return outcome

    def pick(
        self,
        screen_id: str,
        *,
        host: HostGrant | str | None = None,
        scope: AudienceScope | None = None,
        strict: bool = True,
    ) -> PublishOutcome:
        """Select and publish the first legal frame from the ingested real
        record pool for this screen (see :meth:`select`)."""
        return self.select(screen_id, None, host=host, scope=scope, strict=strict)

    # -- withdraw -----------------------------------------------------------
    def withdraw(
        self,
        screen_id: str,
        host: HostGrant | str | None = None,
        *,
        scope: AudienceScope | None = None,
    ) -> ScreenEvent:
        screen = self.get_screen(screen_id)
        grant = self._resolve_host(host)
        self.hosts.check(grant, ACTION_WITHDRAW, screen)
        previous = screen.current
        screen.current = None
        return self._emit(ACTION_WITHDRAW, screen, True, frame=previous, host=grant,
                          scope=scope, reason="" if previous else "already_blank")

    # -- party read-back ----------------------------------------------------
    def _emit_readback(self, ticket_id: str, frame: Frame | None) -> ScreenEvent:
        self._seq += 1
        self._tick += 1
        event = ScreenEvent(
            seq=self._seq, tick=self._tick, action=ACTION_READBACK,
            screen_id="", ok=True, frame_id=frame.frame_id if frame else None,
            host_id="", scope_id="", reason="party_readback",
            detail={"ticket_id": ticket_id})
        self.events.append(event)
        return event

    def party_readback(self, ticket_id: str, viewer: Viewer | None = None) -> PartyReadback:
        """The concerned party may inspect only their own real records and the
        screen events that carried their frames."""
        if viewer is not None and viewer.ticket_id and viewer.ticket_id != ticket_id:
            raise ScreenDenied(R_NOT_PARTY,
                               f"viewer {viewer.viewer_id!r} may not read ticket {ticket_id!r}")
        frames = tuple(f for f in self.frames if f.source_ticket == ticket_id)
        frame_ids = {f.frame_id for f in frames}
        events = tuple(e for e in self.events if e.frame_id in frame_ids
                       or (e.action == ACTION_READBACK
                           and e.detail.get("ticket_id") == ticket_id))
        records = tuple(f.to_record() for f in frames)
        event = self._emit_readback(ticket_id, frames[0] if frames else None)
        return PartyReadback(ticket_id, frames, events + (event,), records)

    def readback(self, ticket_id: str, viewer: Viewer | None = None) -> PartyReadback:
        return self.party_readback(ticket_id, viewer)


# --------------------------------------------------------------------------- #
# ticketing desk -- choices from material, history and promised level
# --------------------------------------------------------------------------- #
@dataclass
class ZoneDesk:
    zone_id: str
    lib: Library
    sheet: HintSheet
    office: Any
    station: Station

    def engine(self) -> Engine:
        return self.office.engine


@dataclass
class Ticket:
    ticket_id: str
    zone_id: str
    sheet_id: str = ""
    promised_level: int = PROMISE_ONE_USEFUL
    holder: str = ""
    receipt: Receipt | None = None


@dataclass
class TicketIssue:
    ticket: Ticket
    receipt: Receipt
    step: Step | None
    choice: DisplayChoice | None
    frame: Frame | None
    ledger_entry: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket.ticket_id,
            "zone_id": self.ticket.zone_id,
            "promised_level": self.ticket.promised_level,
            "receipt": self.receipt.to_json(),
            "step": self.step.to_json() if self.step else None,
            "choice": self.choice.to_dict() if self.choice else None,
            "frame": self.frame.to_record() if self.frame else None,
            "ledger_entry": self.ledger_entry,
        }


@dataclass
class TicketPlan:
    ticket_id: str
    zone_id: str
    wording: str
    promised_level: int
    choices: tuple[DisplayChoice, ...]
    resolved_choice_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id, "zone_id": self.zone_id,
            "wording": self.wording, "promised_level": self.promised_level,
            "resolved_choice_id": self.resolved_choice_id,
            "choices": [c.to_dict() for c in self.choices],
        }


@dataclass
class TicketReadback:
    ticket_id: str
    records: tuple[dict[str, Any], ...]
    survivors: tuple[tuple[str, ...], ...]
    receipt: Receipt | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticket_id": self.ticket_id,
            "records": list(self.records),
            "survivors": [list(a) for a in self.survivors],
            "receipt": self.receipt.to_json() if self.receipt else None,
        }


class TicketDesk:
    """The ticket counter side of the venue.

    It owns one real inner-office station per activity zone (route B) and can
    drive the identical booklet route (A).  Every issued hint is a real station
    delivery and lands in the station ledger; plans are computed with the same
    engine so the choices the screen controller walks are exactly the material
    the desk can redeem.
    """

    def __init__(self, controller: ScreenController | None = None) -> None:
        self.zones: dict[str, ZoneDesk] = {}
        self.tickets: dict[str, Ticket] = {}
        self.controller = controller

    def attach_controller(self, controller: ScreenController) -> "TicketDesk":
        self.controller = controller
        return self

    # -- zone/sheet registration -------------------------------------------
    def register_zone(
        self,
        zone_id: str,
        lib: Library,
        *,
        sheet_id: str | None = None,
        title: str = "",
        promised_level: int = PROMISE_ONE_USEFUL,
        material: Iterable[str] = (),
        channel: str = PUBLIC,
    ) -> ZoneDesk:
        from .desk import InnerOffice
        from .station import OfficeRouteAdapter

        level = promise_level(promised_level)
        sheet = HintSheet(
            sheet_id=sheet_id or f"SHEET-{zone_id}", zone_id=zone_id,
            title=title or f"活动区 {zone_id} 提示单", library=lib.digest,
            promised_level=level, channel=channel)
        office = InnerOffice(lib, withheld=tuple(material))
        station = Station(OfficeRouteAdapter(office))
        zd = ZoneDesk(zone_id=zone_id, lib=lib, sheet=sheet, office=office, station=station)
        self.zones[zone_id] = zd
        if self.controller is not None:
            self.controller.register_library(lib, material=office.material())
        return zd

    def register_ticket(
        self,
        ticket_id: str,
        zone_id: str,
        *,
        promised_level: int | str | None = None,
        holder: str = "",
        receipt: Receipt | None = None,
        sheet_id: str | None = None,
    ) -> Ticket:
        zd = self.zones[zone_id]
        level = promise_level(zd.sheet.promised_level if promised_level is None
                             else promised_level)
        ticket = Ticket(ticket_id=ticket_id, zone_id=zone_id,
                        sheet_id=sheet_id or zd.sheet.sheet_id,
                        promised_level=level, holder=holder, receipt=receipt)
        if ticket.receipt is None:
            ticket.receipt = zd.station.open(ticket_id)
        else:
            zd.station.receive(ticket.receipt)
        self.tickets[ticket_id] = ticket
        return ticket

    def zone(self, zone_id: str) -> ZoneDesk:
        try:
            return self.zones[zone_id]
        except KeyError as exc:
            raise ScreenError(f"no registered zone {zone_id!r}") from exc

    def ticket(self, ticket_id: str) -> Ticket:
        try:
            return self.tickets[ticket_id]
        except KeyError as exc:
            raise ScreenError(f"no registered ticket {ticket_id!r}") from exc

    # -- material ledger (arrivals / recalls) ------------------------------
    def material_contents(self, zone_id: str) -> frozenset[str]:
        return self.zone(zone_id).office.material()

    def page_content(self, zone_id: str, page_id: str) -> str:
        return content_of(self.zone(zone_id).lib, page_id)

    def arrive(self, zone_id: str, content: str) -> None:
        """New material reaches the venue: the content becomes redeemable."""
        self.zone(zone_id).office.restore(content)

    def recall(self, zone_id: str, content: str, note: str = "") -> None:
        """Material is recalled: future draws fall back to substitutes."""
        self.zone(zone_id).office.withhold(content, note)

    # -- history ------------------------------------------------------------
    def history(self, ticket_id: str) -> Receipt:
        ticket = self.ticket(ticket_id)
        assert ticket.receipt is not None
        return ticket.receipt

    def _engine(self, zd: ZoneDesk) -> Engine:
        return zd.office.engine

    def next_wording(self, ticket: Ticket) -> str:
        zd = self.zone(ticket.zone_id)
        menu = zd.station.menu(ticket.receipt)  # type: ignore[arg-type]
        live = [m for m in menu if m["kind"] == "pickup" and m["status"] == "live"]
        if not live:
            # fall back to any askable wording so the engine emits a reviewable refusal
            pickups = [m for m in menu if m["kind"] == "pickup"]
            if pickups:
                return pickups[0]["text"]
            raise ScreenError(f"ticket {ticket.ticket_id!r} has no askable question")
        return live[0]["text"]

    # -- issuing (real delivery through a station) -------------------------
    def issue(
        self,
        ticket_id: str,
        wording: str | None = None,
        *,
        route: str = "office",
        channel: str = PUBLIC,
        frame_id: str | None = None,
        controller: ScreenController | None = None,
        screen_id: str | None = None,
        host: HostGrant | str | None = None,
        scope: AudienceScope | None = None,
    ) -> TicketIssue:
        ticket = self.ticket(ticket_id)
        zd = self.zone(ticket.zone_id)
        wording = wording or self.next_wording(ticket)
        receipt_before = ticket.receipt
        assert receipt_before is not None

        if route == "office":
            station = zd.station
        elif route == "booklet":
            from .booklet import Booklet
            from .station import BookletRouteAdapter
            booklet = Booklet.compile(zd.lib, material=zd.office.material())
            station = Station(BookletRouteAdapter(booklet, zd.lib.truth,
                                                  puzzle_id=zd.lib.puzzle_id))
        else:
            raise ScreenError(f"unknown route {route!r}")

        new_receipt, step, _note = station.ask(receipt_before, wording)
        ticket.receipt = new_receipt
        entry = station.ledger[-1] if station.ledger and step is not None and step.delivered_flag else None

        frame = choice = None
        if step is not None and step.delivered_flag:
            frame = Frame.from_step(
                zd.lib, step, frame_id=frame_id, zone_id=ticket.zone_id,
                sheet_id=ticket.sheet_id, source_ticket=ticket.ticket_id,
                channel=channel, promised_level=ticket.promised_level)
            eng = self._engine(zd)
            before = eng.candidate_answers(receipt_before.transcript)
            after = eng.candidate_answers(new_receipt.transcript)
            eliminated = tuple(sorted(before - after))
            choice = DisplayChoice(
                choice_id=f"CHOICE-{ticket.ticket_id}-{len(new_receipt.transcript)}",
                frame=frame, promised_level=ticket.promised_level,
                useful=len(after) < len(before), safe=len(after) >= 2,
                survivors_before=len(before), survivors_after=len(after),
                eliminated=eliminated, rank=len(new_receipt.transcript),
                kind="substitute" if step.status == "answered" else "primary",
                substitute_of=step.reason or "", available=True, reason=step.reason)
            target = controller or self.controller
            if target is not None:
                target.add_frame(frame)
            if screen_id is not None and target is not None:
                target.publish(screen_id, frame, host=host, scope=scope)

        return TicketIssue(ticket, new_receipt, step, choice, frame, entry)

    # -- planning (displayable choices without needing a new delivery) -----
    def plan(
        self,
        ticket_id: str,
        wording: str | None = None,
        *,
        include_alternatives: bool = True,
        channel: str = PUBLIC,
    ) -> TicketPlan:
        ticket = self.ticket(ticket_id)
        zd = self.zone(ticket.zone_id)
        lib = zd.lib
        eng = self._engine(zd)
        receipt = ticket.receipt
        assert receipt is not None
        wording = wording or self.next_wording(ticket)
        q = eng.question(wording)
        before_worlds = eng.residual(receipt.transcript)
        before = len(eng.answers_in(before_worlds))

        step = eng.decide(lib.truth, receipt.transcript, wording)
        choices: list[DisplayChoice] = []
        resolved_id = ""

        if step.delivered_flag:
            frame = Frame.from_step(
                lib, step, zone_id=ticket.zone_id, sheet_id=ticket.sheet_id,
                source_ticket=ticket.ticket_id, channel=channel,
                promised_level=ticket.promised_level)
            after = eng.candidate_answers(receipt.transcript + (step,))
            choice = DisplayChoice(
                choice_id=f"PLAN-{ticket.ticket_id}-primary", frame=frame,
                promised_level=ticket.promised_level,
                useful=len(after) < before, safe=len(after) >= 2,
                survivors_before=before, survivors_after=len(after),
                eliminated=tuple(sorted(eng.candidate_answers(receipt.transcript) - after)),
                rank=0, kind="substitute" if step.status == "answered" else "primary",
                substitute_of=step.reason, reason=step.reason)
            choices.append(choice)
            resolved_id = choice.choice_id

        if include_alternatives:
            W = before_worlds
            resolved_content = step.content if step.delivered_flag else None
            for rank, pid in enumerate(q.alternatives, start=1):
                page = lib.pages[pid]
                c = content_of(lib, pid)
                if c == resolved_content:
                    # the resolved choice above already is this exact page
                    continue
                held = eng.held(c)
                cand = [w for w in W if lib.give_true_for(page.give, w)]
                after_n = len(eng.answers_in(cand))
                pickup = eng.kind_of(wording) == "pickup"
                ok = (after_n >= 2 and after_n < before) if pickup else (after_n >= 2)
                frame = Frame(
                    frame_id=Frame.derive_id(c, ticket.ticket_id, wording, f"alt:{pid}"),
                    text=page.text, content=c, library=lib.digest,
                    puzzle_id=lib.puzzle_id, zone_id=ticket.zone_id,
                    sheet_id=ticket.sheet_id, source_ticket=ticket.ticket_id,
                    source_wording=wording, source_status="prospective",
                    channel=channel, promised_level=ticket.promised_level,
                    give=tuple(sorted(page.give)), page_id=pid)
                choices.append(DisplayChoice(
                    choice_id=f"PLAN-{ticket.ticket_id}-alt-{pid}", frame=frame,
                    promised_level=ticket.promised_level,
                    useful=bool(pickup and after_n < before), safe=after_n >= 2,
                    survivors_before=before, survivors_after=after_n,
                    rank=rank, kind="alternative", substitute_of=pid,
                    available=held and bool(cand),
                    reason="" if held else "no_material"))
        return TicketPlan(
            ticket_id=ticket_id, zone_id=ticket.zone_id, wording=wording,
            promised_level=ticket.promised_level, choices=tuple(choices),
            resolved_choice_id=resolved_id)

    choices_for = plan

    # -- party read-back across the two routes ------------------------------
    def readback(self, ticket_id: str) -> TicketReadback:
        from .verify import Verifier
        ticket = self.ticket(ticket_id)
        zd = self.zone(ticket.zone_id)
        records: list[dict[str, Any]] = []
        for entry in zd.station.handed_over(ticket_id):
            records.append(entry)
        survivors: tuple[tuple[str, ...], ...] = ()
        if ticket.receipt is not None:
            verifier = Verifier(zd.lib, material=zd.office.material())
            survivors = verifier.replay(ticket.receipt).survivors
        return TicketReadback(ticket_id, tuple(records), survivors, ticket.receipt)


# --------------------------------------------------------------------------- #
# convenience functional API
# --------------------------------------------------------------------------- #
def publish_legal(
    controller: ScreenController,
    screen_id: str,
    candidates: Iterable[Frame | DisplayChoice],
    *,
    host: HostGrant | str,
    scope: AudienceScope,
    strict: bool = True,
) -> PublishOutcome:
    """One-call select-and-publish against a controller."""
    return controller.select(screen_id, candidates, host=host, scope=scope, strict=strict)


# friendly aliases for callers that name the subsystem by its job
ProjectionControl = ScreenController
ProjectionController = ScreenController
ScreenManager = ScreenController
ScreenCaster = ScreenController
CastController = ScreenController
ScreenDesk = ScreenController
ProjectionScreen = Screen
HintFrame = Frame
PromptSheet = HintSheet
DisplayOption = DisplayChoice
PrivacyGuard = PrivacyBoundary
PrivateScreenManager = PrivateScreenPool
Ticketing = TicketDesk
ProjectionError = ScreenError
PermissionDenied = ScreenDenied
TicketOffice = TicketDesk
BoxOffice = TicketDesk
TicketingDesk = TicketDesk
