"""The startup contract check, run before the first sync step (design.md decision 11).

A backend whose tags, keywords or timezone differ from the settings could make the service show
the wrong items or mislabel states, so nothing is read from it until the check passes. A
transport error propagates (an unreachable backend is "degraded", and the check runs again on
the next step); a mismatch raises ``ContractMismatchError`` (state ``misconfigured``). The
findings are fixed codes, never backend text, and are kept for the owner's status page.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from org_vitrine.backend import errors as e
from org_vitrine.backend.contract import ContractReport, Expectations, check_backend
from org_vitrine.backend.reader import BackendReader
from org_vitrine.sync.read_cycle import CycleResult

log = logging.getLogger(__name__)


class ContractGate:
    def __init__(
        self,
        *,
        step: Callable[[], Awaitable[CycleResult]],
        reader: BackendReader,
        expect: Expectations,
        on_report: Callable[[ContractReport], None] = lambda report: None,
    ) -> None:
        self._step = step
        self._reader = reader
        self._expect = expect
        self._on_report = on_report
        self._verified = False

    async def __call__(self) -> CycleResult:
        if not self._verified:
            report = await check_backend(self._reader, self._expect)
            self._on_report(report)
            if not report.ok:
                log.error("backend_contract_mismatch problems=%s", ",".join(report.problems))
                raise e.ContractMismatchError("contract_mismatch")
            for warning in report.warnings:
                log.warning("backend_contract_warning code=%s", warning)
            self._verified = True
        return await self._step()
