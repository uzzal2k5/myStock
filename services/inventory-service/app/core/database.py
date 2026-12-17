from __future__ import annotations

import uuid
from contextlib import AsyncExitStack

from tenant_db import Database

from app.models.assets import DomainCertificate, HardwareAsset, LicenseSubscription, VirtualMachine
from app.services.repositories.interfaces import InventoryUnitOfWork
from app.models.db.inventory_models import (
    DomainCertificateModel,
    HardwareAssetModel,
    LicenseSubscriptionModel,
    VirtualMachineModel,
)
from app.services.repositories.postgres_asset_repository import (
    PostgresAnalyticsQuery,
    PostgresAssetRepository,
    PostgresAssignmentRepository,
    PostgresExpiryQuery,
    PostgresVmOsOptionRepository,
)


class SqlInventoryUnitOfWork(InventoryUnitOfWork):
    def __init__(self, db: Database, tenant_id: uuid.UUID):
        self.db = db
        self.tenant_id = tenant_id
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> "SqlInventoryUnitOfWork":
        s = await self._stack.enter_async_context(self.db.tenant_session(self.tenant_id))
        t = self.tenant_id
        self.vms = PostgresAssetRepository(s, t, VirtualMachineModel, VirtualMachine,
                                           ("hostname", "ip_address", "os_name", "host_node"))
        self.hardware = PostgresAssetRepository(s, t, HardwareAssetModel, HardwareAsset,
                                                ("asset_tag", "serial_number", "manufacturer", "model", "location"))
        self.licenses = PostgresAssetRepository(s, t, LicenseSubscriptionModel, LicenseSubscription,
                                                ("product_name", "vendor", "cost_center"))
        self.domains = PostgresAssetRepository(s, t, DomainCertificateModel, DomainCertificate,
                                               ("domain_name", "registrar_or_ca"))
        self.assignments = PostgresAssignmentRepository(s, t)
        self.expiry = PostgresExpiryQuery(s, t)
        self.analytics = PostgresAnalyticsQuery(s, t)
        self.os_options = PostgresVmOsOptionRepository(s, t)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._stack.__aexit__(*exc)


def uow_factory(db: Database):
    return lambda tenant_id: SqlInventoryUnitOfWork(db, tenant_id)
