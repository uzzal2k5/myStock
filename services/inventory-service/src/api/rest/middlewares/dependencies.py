from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from redis.asyncio import Redis
from tenant_db import Database

from ....application.services.asset_side_effects import AssetSideEffects
from ....application.services.secret_cipher import SecretCipher
from ....application.use_cases.asset_crud import AssetCrud
from ....application.use_cases.expiry_report import ExpiryReport
from ....application.use_cases.hardware_lifecycle import HardwareLifecycle
from ....application.use_cases.reconcile_counters import ReconcileCounters
from ....domain.entities.assets import DomainCertificate, HardwareAsset, LicenseSubscription, VirtualMachine
from ....infrastructure.database.db_connection import uow_factory


@dataclass
class Container:
    db: Database
    redis: Redis
    effects: AssetSideEffects
    cipher: SecretCipher


def container(request: Request) -> Container:
    return request.app.state.container


def vm_crud(request: Request) -> AssetCrud:
    c = container(request)
    return AssetCrud(uow_factory(c.db), "vms", VirtualMachine, c.effects)


def hardware_crud(request: Request) -> AssetCrud:
    c = container(request)
    return AssetCrud(uow_factory(c.db), "hardware", HardwareAsset, c.effects, unique_fields=("asset_tag",))


def license_crud(request: Request) -> AssetCrud:
    c = container(request)
    return AssetCrud(uow_factory(c.db), "licenses", LicenseSubscription, c.effects)


def domain_crud(request: Request) -> AssetCrud:
    c = container(request)
    return AssetCrud(uow_factory(c.db), "domains", DomainCertificate, c.effects)


def hardware_lifecycle(request: Request) -> HardwareLifecycle:
    c = container(request)
    return HardwareLifecycle(uow_factory(c.db), c.effects)


def expiry_report(request: Request) -> ExpiryReport:
    return ExpiryReport(uow_factory(container(request).db))


def reconcile(request: Request) -> ReconcileCounters:
    c = container(request)
    return ReconcileCounters(uow_factory(c.db), c.redis)


def cipher(request: Request) -> SecretCipher:
    return container(request).cipher
