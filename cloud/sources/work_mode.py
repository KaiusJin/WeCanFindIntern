"""A job board's own work-mode field, read as a ``WorkMode``.

Only values a board states count ("remote", "Hybrid", "OnSite"). Anything else
("unspecified", "onsite_or_remote") is None, which leaves the decision to
``derive_work_mode``: a Remote location, then the description.
"""

from __future__ import annotations

import re

from wecanfindintern.domain.normalized_job import WorkMode

_MODES = {
    "remote": WorkMode.REMOTE,
    "fullyremote": WorkMode.REMOTE,
    "hybrid": WorkMode.HYBRID,
    "hybridwork": WorkMode.HYBRID,
    "onsite": WorkMode.ONSITE,
    "inperson": WorkMode.ONSITE,
    "inoffice": WorkMode.ONSITE,
}


def source_work_mode(value: object) -> WorkMode | None:
    """``"OnSite"``, ``"on-site"`` -> ONSITE; unknown values -> None."""
    if not isinstance(value, str):
        return None
    return _MODES.get(re.sub(r"[^a-z]", "", value.casefold()))
