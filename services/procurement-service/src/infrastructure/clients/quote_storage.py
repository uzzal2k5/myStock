"""Stores vendor quotes under the tenant's dynamic ``storage_paths.procurement_quotes_dir``."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from common_errors import BadRequestError
from dynamic_config import DynamicConfigManager

SETTING_KEY = "procurement_quotes_dir"


class DynamicPathQuoteStorage:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

    async def _dir(self, tenant_id: uuid.UUID, record_id: uuid.UUID) -> Path:
        root = await self.config.get_dynamic_directory(tenant_id, SETTING_KEY)
        target = (root / str(record_id)).resolve()
        if root not in target.parents:  # defence in depth; record_id is a UUID
            raise BadRequestError("Invalid storage path")
        return target

    async def save(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str, data: bytes) -> None:
        directory = await self._dir(tenant_id, record_id)

        def _write() -> None:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / stored_name
            with open(path, "xb") as fh:  # never overwrite
                fh.write(data)

        await asyncio.to_thread(_write)

    async def path_for(self, tenant_id: uuid.UUID, record_id: uuid.UUID, stored_name: str) -> Path:
        return (await self._dir(tenant_id, record_id)) / Path(stored_name).name
