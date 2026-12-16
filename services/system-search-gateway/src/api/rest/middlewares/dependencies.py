from __future__ import annotations

from dataclasses import dataclass

from dynamic_config import DynamicConfigManager, SettingsCipher
from fastapi import Request
from tenant_db import Database

from ....application.use_cases.global_search import GlobalSearch
from ....application.use_cases.manage_settings import SettingsAdministration, SettingsEvents
from ....domain.repositories.interfaces import SearchIndex
from ....infrastructure.database.db_connection import uow_factory


@dataclass
class Container:
    db: Database
    cipher: SettingsCipher
    config: DynamicConfigManager
    events: SettingsEvents
    index: SearchIndex


def settings_admin(request: Request) -> SettingsAdministration:
    c: Container = request.app.state.container
    return SettingsAdministration(uow_factory(c.db), c.cipher, c.config, c.events)


def global_search(request: Request) -> GlobalSearch:
    return GlobalSearch(request.app.state.container.index)
