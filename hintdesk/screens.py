"""Plural-name alias for :mod:`hintdesk.screen`.

The canonical implementation lives in ``screen.py``; this module gives callers
that think in terms of "the screens" a stable import path.
"""

from .screen import *  # noqa: F401,F403
from .screen import (  # noqa: F401
    AudienceScope,
    BoundaryVerdict,
    DisplayChoice,
    Frame,
    HostGrant,
    HostRegistry,
    HintSheet,
    PrivacyBoundary,
    PrivateScreenPool,
    PublishOutcome,
    Screen,
    ScreenController,
    ScreenDenied,
    ScreenEvent,
    TicketDesk,
    Viewer,
    choose_legal_frame,
)
from .venue import Venue  # noqa: F401
