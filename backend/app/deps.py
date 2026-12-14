from dataclasses import dataclass

from fastapi import Request

from app.agents.copilot import Copilot
from app.container import Container
from app.services.audit import Audit
from app.services.ledger import Ledger
from app.services.planning import Planning
from app.services.proposals import Proposals


@dataclass
class Services:
    c: Container
    ledger: Ledger
    planning: Planning
    proposals: Proposals
    copilot: Copilot
    audit: Audit


def build_services(c: Container) -> Services:
    ledger = Ledger(c)
    planning = Planning(c, ledger)
    proposals = Proposals(c, ledger, planning)
    return Services(c, ledger, planning, proposals, Copilot(c, ledger, planning, proposals), Audit(c))


def svc(request: Request) -> Services:
    return request.app.state.services
