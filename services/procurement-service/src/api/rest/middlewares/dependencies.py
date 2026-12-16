from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from tenant_db import Database

from ....application.services.ports import InventoryGateway, ProcurementEffects, QuoteStorage
from ....application.use_cases.procurement_workflow import ProcurementWorkflow
from ....infrastructure.database.db_connection import uow_factory


@dataclass
class Container:
    db: Database
    inventory: InventoryGateway
    storage: QuoteStorage
    effects: ProcurementEffects
    max_upload_bytes: int


def workflow(request: Request) -> ProcurementWorkflow:
    c: Container = request.app.state.container
    return ProcurementWorkflow(uow_factory(c.db), c.inventory, c.storage, c.effects, c.max_upload_bytes)
