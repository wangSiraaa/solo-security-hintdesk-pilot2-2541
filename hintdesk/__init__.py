"""hintdesk — candidate-honest hint issuance.

Public surface
--------------
Library            immutable puzzle content (fields, statements, pages, questions)
Engine             the shared issuance rules (used by both routes and the auditor)
Booklet            route A -- precompiled branches for an external hint-giver
InnerOffice        route B -- holds usable material, answers from a receipt live
Station            serves a reader, builds/continues receipts
Verifier           independent replay of a receipt under each hypothesised truth
Curator            intake that vets a new library and reports fulfilment
AuditLog           hash-chained reviewable history for desks and cabinets
publishing         version + material-scope publication sign-off (审签),
                   curator feasibility proofs (可办证明), approver capacity,
                   cabinet handler badges (挂牌人)
cabinet            external school cabinets: receive credentials, shelve /
                   switch version / lock withdrawn material, reader boundary,
                   cross-machine fleet history
"""

from .content import ContentError, Field, Library, Page, Question, Statement
from .engine import (
    CHANGED, FINAL, LIVE, PICKUP, REFUSED, SPENT, WITHDRAWN,
    Decision, Delivered, Engine, Step, content_of,
)
from .receipts import Receipt, ReceiptError
from .booklet import Booklet, CannotFulfil
from .desk import InnerOffice
from .station import BookletRouteAdapter, OfficeRouteAdapter, Station
from .verify import ReplayReport, Verifier
from .curator import (
    Curator, FulfilmentReport, PickupCheck, RoundOutcome,
)
from .audit import AuditEvent, AuditLog
from .publishing import (
    Approver, AuthorityError, CuratorSide, FeasibilityProof, MaterialScope,
    OperatorBadge, PublishingError, SigningCapacityError, SigningError,
    Signoff, SigningDesk, Version, issue_badge, FULL, BATCH,
)
from .cabinet import (
    ApplyResult, Cabinet, CabinetAuthError, CabinetError, CabinetFleet,
    CabinetRejected, ReceivePolicy, ReaderEndpoint, Shelf,
    credential_fingerprint,
)

__all__ = [
    "ContentError", "Field", "Library", "Page", "Question", "Statement",
    "CHANGED", "FINAL", "LIVE", "PICKUP", "REFUSED", "SPENT", "WITHDRAWN",
    "Decision", "Delivered", "Engine", "Step", "content_of",
    "Receipt", "ReceiptError", "Booklet", "CannotFulfil", "InnerOffice",
    "BookletRouteAdapter", "OfficeRouteAdapter", "Station",
    "ReplayReport", "Verifier",
    "Curator", "FulfilmentReport", "PickupCheck", "RoundOutcome",
    "AuditEvent", "AuditLog",
    "Approver", "AuthorityError", "CuratorSide", "FeasibilityProof",
    "MaterialScope", "OperatorBadge", "PublishingError",
    "SigningCapacityError", "SigningError", "Signoff", "SigningDesk",
    "Version", "issue_badge", "FULL", "BATCH",
    "ApplyResult", "Cabinet", "CabinetAuthError", "CabinetError",
    "CabinetFleet", "CabinetRejected", "ReceivePolicy", "ReaderEndpoint",
    "Shelf", "credential_fingerprint",
]
