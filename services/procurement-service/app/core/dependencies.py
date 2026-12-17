from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from tenant_db import Database

from app.services.ports import InventoryGateway, PeopleDirectory, ProcurementEffects, QuoteStorage
from app.services.procurement_workflow import ProcurementWorkflow
from app.core.database import uow_factory


@dataclass
class Container:
    db: Database
    inventory: InventoryGateway
    people: PeopleDirectory
    storage: QuoteStorage
    effects: ProcurementEffects
    max_upload_bytes: int


def workflow(request: Request) -> ProcurementWorkflow:
    c: Container = request.app.state.container
    return ProcurementWorkflow(uow_factory(c.db), c.inventory, c.people, c.storage, c.effects, c.max_upload_bytes)
