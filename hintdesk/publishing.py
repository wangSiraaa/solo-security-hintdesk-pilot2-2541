"""Publication sign-off for new workbook editions (出版审签).

This layer is the answer to "the temporary acceptor has changed shifts -- who
may still deliver a new workbook version into an external school cabinet?".
It adds the missing publication gate on top of the honest issuance engine:

* :class:`Version` -- a specific library edition, identified by its puzzle id,
  its content-data digest (``Library.digest``) and a human version id such as
  ``workbook-v2-substitute-first``.  Sign-off is *specific to a version*;
* :class:`MaterialScope` -- the exact range of page *contents* a credential
  covers.  Sign-off is therefore also *specific to a material range*: a full
  centralized edition sign-off (``scope_kind="full"``) and a narrow lawful
  batch (``scope_kind="batch"``) are different credentials, and a cabinet may
  receive only the range its policy allows;
* :class:`FeasibilityProof` -- the curation side's 可办证明.  It carries the
  ``Curator.admit`` verdict plus the *actual* round results of the routes run,
  so the same gate can back the ordinary original path
  (``["spent", "spent"]``) and the compliant substitute-first supplement path
  (``["answered", "spent"]``), and it records material withdrawn inside the
  evidence window;
* :class:`Signoff` -- the approver's signed credential binding version, scope
  and proof.  An empty signer or an empty/bad signature is never valid;
* :class:`SigningDesk` -- the on-duty approver with a per-shift capacity (one
  new version in the scenario) and optional effective time gates (the old
  compat cabinet may switch only after the evening class);
* :class:`OperatorBadge` -- the external cabinet's 挂牌人 (registered
  handler) credential: a signed, time-bounded authority for one cabinet.

All credentials are deterministic, tamper-evident canonical hashes in the
same spirit as :class:`hintdesk.receipts.Receipt`; there are no third-party
dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping

from .audit import (
    AuditLog, PROOF_ISSUED, SIGNOFF_CREATED,
)
from .content import Library
from .curator import Curator
from .engine import content_of
from .util import digest

# --------------------------------------------------------------------------- #
# errors
# --------------------------------------------------------------------------- #
class PublishingError(ValueError):
    """A publication credential or signing action is invalid."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason if not detail else f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class SigningError(PublishingError):
    """A sign-off cannot be created or verified."""


class SigningCapacityError(SigningError):
    """The on-duty approver has no remaining capacity for a new version."""


class AuthorityError(PublishingError):
    """A 挂牌人 badge is missing, empty, forged, expired or out of scope."""


# --------------------------------------------------------------------------- #
# material scope and version
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class MaterialScope:
    """The exact set of page contents a publication credential covers."""

    library_digest: str
    contents: frozenset[str]
    page_ids: tuple[str, ...] = ()
    label: str = ""

    def __post_init__(self) -> None:
        if not self.contents:
            raise SigningError("empty_scope",
                               "a material scope must cover at least one page content")
        if not self.library_digest:
            raise SigningError("scope_without_library",
                               "a scope must name the library version it belongs to")

    @staticmethod
    def from_pages(lib: Library, page_ids: Iterable[str], *,
                   label: str = "") -> "MaterialScope":
        ids = tuple(dict.fromkeys(page_ids))
        unknown = [pid for pid in ids if pid not in lib.pages]
        if unknown:
            raise SigningError("unknown_page_in_scope",
                               f"pages not in {lib.puzzle_id!r}: {unknown}")
        contents = frozenset(content_of(lib, pid) for pid in ids)
        return MaterialScope(lib.digest, contents, ids, label)

    @staticmethod
    def all_pages(lib: Library, *, label: str = "full") -> "MaterialScope":
        return MaterialScope.from_pages(lib, tuple(lib.pages), label=label)

    @property
    def size(self) -> int:
        return len(self.contents)

    def covers(self, content: str) -> bool:
        return content in self.contents

    def contains(self, other: "MaterialScope") -> bool:
        return self.library_digest == other.library_digest and \
            other.contents <= self.contents

    def missing(self, required: Iterable[str]) -> frozenset[str]:
        return frozenset(required) - self.contents

    def digest(self) -> str:
        return digest(self.to_json())

    def to_json(self) -> dict[str, Any]:
        return {
            "library_digest": self.library_digest,
            "label": self.label,
            "page_ids": list(self.page_ids),
            "contents": sorted(self.contents),
        }

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "MaterialScope":
        return MaterialScope(
            library_digest=d["library_digest"],
            contents=frozenset(d.get("contents", [])),
            page_ids=tuple(d.get("page_ids", ())),
            label=d.get("label", ""),
        )


@dataclass
class Version:
    """A specific workbook edition: data + stable version identity."""

    version_id: str
    lib: Library
    kind: str = "edition"          # original | supplement | compat | batch
    note: str = ""

    def __post_init__(self) -> None:
        if not self.version_id:
            raise PublishingError("empty_version_id")

    @property
    def puzzle_id(self) -> str:
        return self.lib.puzzle_id

    @property
    def digest(self) -> str:
        return self.lib.digest

    def scope(self, page_ids: Iterable[str], *, label: str = "batch") -> MaterialScope:
        return MaterialScope.from_pages(self.lib, page_ids, label=label)

    def full_scope(self, *, label: str = "full") -> MaterialScope:
        return MaterialScope.all_pages(self.lib, label=label)

    def all_contents(self) -> frozenset[str]:
        return frozenset(content_of(self.lib, pid) for pid in self.lib.pages)


# --------------------------------------------------------------------------- #
# curator feasibility proof (可办证明)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FeasibilityProof:
    """Curator evidence that a version really redeems two pickups.

    The proof is self-authenticating (``digest`` covers the whole body).  Its
    ``runs`` hold the real per-route round summaries, so reviewers can see
    *which actual delivery results* back the version -- the ordinary
    ``spent/spent`` original path or a ``answered/spent`` substitute-first
    supplement path.
    """

    proof_id: str
    version_id: str
    library_digest: str
    puzzle_id: str
    admit: dict[str, Any]
    runs: tuple[dict[str, Any], ...] = ()
    issued_by: str = "curator"
    window: dict[str, Any] = field(default_factory=dict)
    digest: str = ""

    def unsigned_body(self) -> dict[str, Any]:
        return {
            "proof_id": self.proof_id,
            "version_id": self.version_id,
            "library_digest": self.library_digest,
            "puzzle_id": self.puzzle_id,
            "admit": self.admit,
            "runs": list(self.runs),
            "issued_by": self.issued_by,
            "window": self.window,
        }

    def compute_digest(self) -> str:
        return digest(self.unsigned_body())

    def signed(self) -> "FeasibilityProof":
        return replace(self, digest=self.compute_digest())

    def verify(self) -> bool:
        """Integrity only; use :attr:`credible` for the fulfilment verdict."""
        return self.digest != "" and self.digest == self.compute_digest()

    @property
    def credible(self) -> bool:
        """The version is admitted with two useful pickups and at least one
        fully recorded, checked two-pickup round backing it."""
        if not self.verify():
            return False
        if not self.admit.get("two_useful"):
            return False
        return any(
            run.get("ok") and len(run.get("pickups", ())) == 2
            and all(p.get("useful") and p.get("safe") for p in run["pickups"])
            for run in self.runs
        )

    def path_statuses(self, route: str | None = None) -> tuple[str, ...]:
        """Actual delivery statuses of the recorded round(s), e.g.
        ``("spent", "spent")`` or ``("answered", "spent")``."""
        for run in self.runs:
            if route is not None and run.get("route") != route:
                continue
            return tuple(p["status"] for p in run.get("pickups", ()))
        return ()

    def survivor_counts(self, route: str | None = None) -> tuple[int, ...]:
        for run in self.runs:
            if route is not None and run.get("route") != route:
                continue
            return tuple(len(p.get("survivors", ())) for p in run.get("pickups", ()))
        return ()

    def to_json(self) -> dict[str, Any]:
        out = self.unsigned_body()
        out["digest"] = self.digest
        return out

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "FeasibilityProof":
        return FeasibilityProof(
            proof_id=d["proof_id"], version_id=d["version_id"],
            library_digest=d["library_digest"], puzzle_id=d["puzzle_id"],
            admit=dict(d.get("admit", {})),
            runs=tuple(d.get("runs", ())), issued_by=d.get("issued_by", "curator"),
            window=dict(d.get("window", {})), digest=d.get("digest", ""),
        )


class CuratorSide:
    """The curation side: issue a :class:`FeasibilityProof` for a version.

    Runs the existing intake (``Curator.admit``) and real rounds on every
    requested route, so the proof is always backed by actual pickup results
    rather than a label.  ``withheld`` lets the proof record the effect of
    material lawfully withdrawn inside the evidence window.
    """

    def __init__(self, log: AuditLog | None = None):
        self.log = log or AuditLog(owner="curator")
        self._counter = 0

    def issue(self, version: Version, *,
              routes: tuple[str, ...] = ("office", "booklet"),
              material: Iterable[str] | None = None,
              at: int | str = 0,
              window: Mapping[str, Any] | None = None) -> FeasibilityProof:
        cur = Curator(version.lib, material=material)
        report = cur.admit()
        runs = tuple(cur.run_round(route).summary() for route in routes)
        self._counter += 1
        proof = FeasibilityProof(
            proof_id=f"proof-{version.version_id}-{self._counter}",
            version_id=version.version_id,
            library_digest=version.digest,
            puzzle_id=version.puzzle_id,
            admit=report.summary(),
            runs=runs,
            window=dict(window or {}),
        ).signed()
        self.log.append(
            PROOF_ISSUED, actor="curator", at=at, target=version.version_id,
            proof_id=proof.proof_id, library_digest=version.digest,
            two_useful=bool(report.two_useful),
            paths={r.get("route"): [p["status"] for p in r.get("pickups", ())]
                   for r in runs},
            withheld=sorted(material or ()),
        )
        return proof


# --------------------------------------------------------------------------- #
# approver and cabinet handler badges
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Approver:
    """The on-duty publication approver (当班审批)."""

    approver_id: str
    name: str
    shift: str = "on-duty"
    capacity: int = 1
    role: str = "publication_approver"

    def __post_init__(self) -> None:
        if not self.approver_id or not self.name:
            raise SigningError("empty_signer",
                               "an approver must carry a non-empty id and name")
        if self.capacity < 0:
            raise SigningError("bad_capacity")


@dataclass(frozen=True)
class OperatorBadge:
    """A cabinet's registered handler tag (外校柜挂牌人).

    The badge is signed by the issuing school authority and bounds the
    handler to one cabinet, a set of actions (``cabinet_handler`` is the
    wildcard for cabinet management), and a validity window (logical ticks).
    """

    operator_id: str
    name: str
    cabinet_id: str
    authority: str = "school-authority"
    roles: tuple[str, ...] = ("cabinet_handler",)
    valid_from: int = 0
    valid_until: int = 10**9
    revoked: bool = False
    signature: str = ""

    def unsigned_body(self) -> dict[str, Any]:
        return {
            "operator_id": self.operator_id,
            "name": self.name,
            "cabinet_id": self.cabinet_id,
            "authority": self.authority,
            "roles": list(self.roles),
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "revoked": self.revoked,
        }

    def compute_signature(self) -> str:
        return digest({"badge": self.unsigned_body(), "authority": self.authority})

    def signed(self) -> "OperatorBadge":
        return replace(self, signature=self.compute_signature())

    def verify(self, *, at: int | str = 0, cabinet_id: str | None = None,
               action: str = "") -> None:
        """Raise :class:`AuthorityError` unless the badge may act now."""
        if not self.operator_id or not self.name:
            raise AuthorityError("empty_operator", "cabinet handler identity is empty")
        if not self.signature:
            raise AuthorityError("empty_signature", "handler badge carries no signature")
        if self.signature != self.compute_signature():
            raise AuthorityError("bad_badge_signature",
                                 f"badge {self.operator_id!r} failed authority check")
        if self.revoked:
            raise AuthorityError("badge_revoked",
                                 f"handler {self.operator_id!r} has been revoked")
        try:
            tick = int(at)
        except (TypeError, ValueError):
            tick = 0
        if not (self.valid_from <= tick <= self.valid_until):
            raise AuthorityError("badge_out_of_window",
                                 f"badge {self.operator_id!r} not valid at tick {at!r}")
        if cabinet_id is not None and self.cabinet_id != cabinet_id:
            raise AuthorityError("wrong_cabinet",
                                 f"badge is for {self.cabinet_id!r}, "
                                 f"not {cabinet_id!r}")
        if action and "cabinet_handler" not in self.roles and action not in self.roles:
            raise AuthorityError("action_not_authorized",
                                 f"handler {self.operator_id!r} lacks {action!r}")

    def to_json(self) -> dict[str, Any]:
        out = self.unsigned_body()
        out["signature"] = self.signature
        return out

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "OperatorBadge":
        return OperatorBadge(
            operator_id=d["operator_id"], name=d["name"],
            cabinet_id=d["cabinet_id"], authority=d.get("authority", "school-authority"),
            roles=tuple(d.get("roles", ("cabinet_handler",))),
            valid_from=int(d.get("valid_from", 0)),
            valid_until=int(d.get("valid_until", 10**9)),
            revoked=bool(d.get("revoked", False)), signature=d.get("signature", ""),
        )


def issue_badge(operator_id: str, name: str, cabinet_id: str, *,
                roles: Iterable[str] = ("cabinet_handler",),
                valid_from: int = 0, valid_until: int = 10**9,
                authority: str = "school-authority") -> OperatorBadge:
    """Mint a signed handler badge (the school authority's side)."""
    return OperatorBadge(
        operator_id=operator_id, name=name, cabinet_id=cabinet_id,
        authority=authority, roles=tuple(roles),
        valid_from=valid_from, valid_until=valid_until,
    ).signed()


# --------------------------------------------------------------------------- #
# sign-off credential and signing desk
# --------------------------------------------------------------------------- #
FULL = "full"        # centralized, complete compatibility edition sign-off
BATCH = "batch"      # a lawful material range batched under current capacity


@dataclass(frozen=True)
class Signoff:
    """A signed publication credential specific to one version + scope."""

    signoff_id: str
    version_id: str
    library_digest: str
    puzzle_id: str
    scope: MaterialScope
    proof: FeasibilityProof
    signer_id: str
    signer_name: str
    shift: str
    seq_in_shift: int
    issued_at: int | str = 0
    effective_after: int | None = None
    scope_kind: str = BATCH
    note: str = ""
    signature: str = ""

    def unsigned_body(self) -> dict[str, Any]:
        return {
            "signoff_id": self.signoff_id,
            "version_id": self.version_id,
            "library_digest": self.library_digest,
            "puzzle_id": self.puzzle_id,
            "scope": self.scope.to_json(),
            "proof": self.proof.to_json(),
            "signer_id": self.signer_id,
            "signer_name": self.signer_name,
            "shift": self.shift,
            "seq_in_shift": self.seq_in_shift,
            "issued_at": self.issued_at,
            "effective_after": self.effective_after,
            "scope_kind": self.scope_kind,
            "note": self.note,
        }

    def compute_signature(self) -> str:
        return digest(self.unsigned_body())

    def signed(self) -> "Signoff":
        return replace(self, signature=self.compute_signature())

    @property
    def is_signed(self) -> bool:
        return bool(self.signature) and bool(self.signer_id)

    def verify(self) -> None:
        """Validate signer presence and the tamper-evident signature."""
        if not self.signer_id or not self.signer_name:
            raise SigningError("empty_signer", "sign-off has no approver identity")
        if not self.signature:
            raise SigningError("empty_signature",
                               f"sign-off {self.signoff_id!r} carries an empty signature")
        if self.signature != self.compute_signature():
            raise SigningError("bad_signature",
                               f"sign-off {self.signoff_id!r} fails signature check")
        if self.library_digest != self.scope.library_digest:
            raise SigningError("scope_version_mismatch",
                               "scope belongs to a different library digest")
        if self.proof.library_digest != self.library_digest:
            raise SigningError("proof_version_mismatch",
                               "proof is for a different library digest")
        if self.proof.version_id != self.version_id:
            raise SigningError("proof_version_mismatch",
                               "proof is for a different version id")
        if not self.proof.verify():
            raise SigningError("bad_proof", "feasibility proof integrity check failed")

    def to_json(self) -> dict[str, Any]:
        out = self.unsigned_body()
        out["signature"] = self.signature
        return out

    @staticmethod
    def from_json(d: Mapping[str, Any]) -> "Signoff":
        return Signoff(
            signoff_id=d["signoff_id"], version_id=d["version_id"],
            library_digest=d["library_digest"], puzzle_id=d["puzzle_id"],
            scope=MaterialScope.from_json(d["scope"]),
            proof=FeasibilityProof.from_json(d["proof"]),
            signer_id=d.get("signer_id", ""), signer_name=d.get("signer_name", ""),
            shift=d.get("shift", ""), seq_in_shift=int(d.get("seq_in_shift", 0)),
            issued_at=d.get("issued_at", 0),
            effective_after=d.get("effective_after"),
            scope_kind=d.get("scope_kind", BATCH), note=d.get("note", ""),
            signature=d.get("signature", ""),
        )


class SigningDesk:
    """The on-duty approver's desk: capacity-governed, audited sign-off."""

    def __init__(self, approver: Approver, log: AuditLog | None = None):
        self.approver = approver
        self.log = log or AuditLog(owner=f"signing:{approver.approver_id}")
        self.signoffs: list[Signoff] = []

    @property
    def used_capacity(self) -> int:
        return len(self.signoffs)

    @property
    def remaining_capacity(self) -> int:
        return max(0, self.approver.capacity - self.used_capacity)

    def sign(self, version: Version, scope: MaterialScope, proof: FeasibilityProof,
             *, at: int | str = 0, effective_after: int | None = None,
             scope_kind: str = BATCH, note: str = "") -> Signoff:
        """Issue one signed credential, consuming one unit of shift capacity."""
        if self.remaining_capacity <= 0:
            self.log.append(
                SIGNOFF_CREATED, actor=self.approver.approver_id, at=at,
                target=version.version_id, accepted=False,
                reason="approver_capacity_exhausted",
                used=self.used_capacity, capacity=self.approver.capacity,
            )
            raise SigningCapacityError(
                "approver_capacity_exhausted",
                f"approver {self.approver.approver_id!r} may handle only "
                f"{self.approver.capacity} new version(s) this shift "
                f"({self.used_capacity} already signed)",
            )
        if not proof.credible:
            raise SigningError(
                "proof_not_credible",
                f"version {version.version_id!r} has no verified two-pickup proof",
            )
        if proof.library_digest != version.digest or \
                proof.version_id != version.version_id:
            raise SigningError("proof_version_mismatch",
                               "proof does not match the version being signed")
        if scope.library_digest != version.digest:
            raise SigningError("scope_version_mismatch",
                               "scope is bound to another library version")
        outside = scope.contents - version.all_contents()
        if outside:
            raise SigningError("scope_not_in_version",
                               f"scope covers contents absent from {version.version_id!r}")
        if scope_kind == FULL and scope.contents != version.all_contents():
            raise SigningError("full_scope_incomplete",
                               "a full centralized sign-off must cover every page content")

        seq = len(self.signoffs) + 1
        signoff = Signoff(
            signoff_id=f"sign-{self.approver.approver_id}-{seq}",
            version_id=version.version_id,
            library_digest=version.digest,
            puzzle_id=version.puzzle_id,
            scope=scope, proof=proof,
            signer_id=self.approver.approver_id,
            signer_name=self.approver.name,
            shift=self.approver.shift,
            seq_in_shift=seq, issued_at=at,
            effective_after=effective_after,
            scope_kind=scope_kind, note=note,
        ).signed()
        signoff.verify()
        self.signoffs.append(signoff)
        self.log.append(
            SIGNOFF_CREATED, actor=self.approver.approver_id, at=at,
            target=version.version_id, accepted=True,
            signoff_id=signoff.signoff_id, scope_digest=scope.digest(),
            scope_label=scope.label, scope_kind=scope_kind,
            scope_size=scope.size, effective_after=effective_after,
            remaining_capacity=self.remaining_capacity,
        )
        return signoff

    def sign_batch(self, version: Version, page_ids: Iterable[str],
                   proof: FeasibilityProof, *, label: str = "batch",
                   at: int | str = 0, note: str = "") -> Signoff:
        return self.sign(version, version.scope(page_ids, label=label), proof,
                          at=at, scope_kind=BATCH, note=note)

    def sign_full(self, version: Version, proof: FeasibilityProof, *,
                  effective_after: int | None = None, at: int | str = 0,
                  note: str = "") -> Signoff:
        return self.sign(version, version.full_scope(), proof, at=at,
                         effective_after=effective_after, scope_kind=FULL, note=note)
