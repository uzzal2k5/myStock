from __future__ import annotations

from dataclasses import dataclass

from dynamic_config import DynamicConfigManager, SettingsCipher
from fastapi import Request
from tenant_db import Database

from app.services.global_search import GlobalSearch
from app.services.manage_settings import SettingsAdministration, SettingsEvents
from app.services.meeting_integrations import Connectors, MeetingIntegrations
from app.services.repositories.interfaces import SearchIndex
from app.core.database import uow_factory


@dataclass
class Container:
    db: Database
    cipher: SettingsCipher
    config: DynamicConfigManager
    events: SettingsEvents
    index: SearchIndex
    connectors: Connectors


def settings_admin(request: Request) -> SettingsAdministration:
    c: Container = request.app.state.container
    return SettingsAdministration(uow_factory(c.db), c.cipher, c.config, c.events)


def global_search(request: Request) -> GlobalSearch:
    return GlobalSearch(request.app.state.container.index)


def meeting_integrations(request: Request) -> MeetingIntegrations:
    c: Container = request.app.state.container
    return MeetingIntegrations(uow_factory(c.db), c.cipher, settings_admin(request), c.connectors)
