"""Hint-issuance desk: two candidate-honest hints per ticket, replayable.

Public surface
--------------
Library            immutable puzzle content (fields, statements, pages, questions)
Engine             the shared issuance rules (used by both routes and the auditor)
Booklet            route A -- precompiled branches for an external hint-giver
InnerOffice        route B -- holds usable material, answers from a receipt live
Station            serves a reader, builds/continues receipts
Verifier           independent replay of a receipt under each hypothesised truth
Curator            intake that vets a new library and reports fulfilment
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
from .screen import (
    ALL_ACTIONS,
    PRIVATE,
    PRIVATE_SCREEN,
    PUBLIC,
    PUBLIC_SCREEN,
    ACTION_PUBLISH,
    ACTION_WITHDRAW,
    ACTION_READBACK,
    EVENT_PUBLISHED,
    EVENT_WITHDRAWN,
    EVENT_DENIED,
    EVENT_CONNECTED,
    EVENT_READBACK,
    R_HOST_REQUIRED,
    R_HOST_UNKNOWN,
    R_HOST_NOT_AUTHORIZED,
    R_SCREEN_UNKNOWN,
    R_DEVICE_UNKNOWN,
    R_DEVICE_UNPAIRED,
    R_DEVICE_ZONE_MISMATCH,
    R_VIEWER_OUT_OF_SCOPE,
    R_TICKET_ZONE_MISMATCH,
    R_NO_VACANCY,
    R_DEVICE_NOT_CONNECTED,
    R_OWNER_MISMATCH,
    R_CHANNEL_DENIED,
    R_BOUNDARY_REVEAL,
    R_BOUNDARY_CONTRADICTION,
    R_NO_LEGAL_FRAME,
    R_NOT_PARTY,
    PROMISE_ONE_USEFUL,
    PROMISE_TWO_PICKUPS,
    Audience,
    AudienceScope,
    AudienceBoundary,
    BoundaryGuard,
    BoundaryVerdict,
    CueSheet,
    Device,
    DeviceLease,
    DeviceRegistry,
    DisplayChoice,
    Frame,
    FrameChoice,
    HostGrant,
    HostRegistry,
    HintSheet,
    PartyReadback,
    PrivacyBoundary,
    PrivateScreenPool,
    PublishOutcome,
    Screen,
    ScreenController,
    ScreenDenied,
    ScreenError,
    ScreenEvent,
    TicketDesk,
    TicketIssue,
    TicketPlan,
    TicketReadback,
    Viewer,
    ViewerVerdict,
    choose_legal_frame,
    content_give_map,
    promise_level,
    publish_legal,
)
from .venue import (
    DemoReport,
    Venue,
    build_main_venue,
    load_venue_library,
    run_demo,
)

__all__ = [
    "ContentError", "Field", "Library", "Page", "Question", "Statement",
    "CHANGED", "FINAL", "LIVE", "PICKUP", "REFUSED", "SPENT", "WITHDRAWN",
    "Decision", "Delivered", "Engine", "Step", "content_of",
    "Receipt", "ReceiptError", "Booklet", "CannotFulfil", "InnerOffice",
    "BookletRouteAdapter", "OfficeRouteAdapter", "Station",
    "ReplayReport", "Verifier",
    "Curator", "FulfilmentReport", "PickupCheck", "RoundOutcome",
    # screen permission / projection control
    "ALL_ACTIONS", "PRIVATE", "PRIVATE_SCREEN", "PUBLIC", "PUBLIC_SCREEN",
    "ACTION_PUBLISH", "ACTION_WITHDRAW", "ACTION_READBACK",
    "EVENT_PUBLISHED", "EVENT_WITHDRAWN", "EVENT_DENIED",
    "EVENT_CONNECTED", "EVENT_READBACK",
    "R_HOST_REQUIRED", "R_HOST_UNKNOWN", "R_HOST_NOT_AUTHORIZED",
    "R_SCREEN_UNKNOWN", "R_DEVICE_UNKNOWN", "R_DEVICE_UNPAIRED",
    "R_DEVICE_ZONE_MISMATCH", "R_VIEWER_OUT_OF_SCOPE",
    "R_TICKET_ZONE_MISMATCH", "R_NO_VACANCY", "R_DEVICE_NOT_CONNECTED",
    "R_OWNER_MISMATCH", "R_CHANNEL_DENIED", "R_BOUNDARY_REVEAL",
    "R_BOUNDARY_CONTRADICTION", "R_NO_LEGAL_FRAME", "R_NOT_PARTY",
    "PROMISE_ONE_USEFUL", "PROMISE_TWO_PICKUPS",
    "Audience", "AudienceScope", "AudienceBoundary", "BoundaryGuard",
    "BoundaryVerdict", "CueSheet", "Device", "DeviceLease", "DeviceRegistry",
    "DisplayChoice", "Frame", "FrameChoice", "HostGrant", "HostRegistry",
    "HintSheet", "PartyReadback", "PrivacyBoundary", "PrivateScreenPool",
    "PublishOutcome", "Screen", "ScreenController", "ScreenDenied",
    "ScreenError", "ScreenEvent", "TicketDesk", "TicketIssue", "TicketPlan",
    "TicketReadback", "Viewer", "ViewerVerdict", "choose_legal_frame",
    "content_give_map", "promise_level", "publish_legal",
    # venue scenario
    "DemoReport", "Venue", "build_main_venue", "load_venue_library", "run_demo",
]
