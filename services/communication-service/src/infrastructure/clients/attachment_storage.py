"""Email attachments under the tenant's dynamic ``storage_paths.email_attachments_dir``."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from dynamic_config import DynamicConfigManager

SETTING_KEY = "email_attachments_dir"


class DynamicPathAttachmentStorage:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

    async def save(self, tenant_id: uuid.UUID, stored_name: str, data: bytes) -> None:
        directory = await self.config.get_dynamic_directory(tenant_id, SETTING_KEY)
        path = directory / Path(stored_name).name

        def _write() -> None:
            with open(path, "xb") as fh:
                fh.write(data)

        await asyncio.to_thread(_write)

    async def path_for(self, tenant_id: uuid.UUID, stored_name: str) -> Path:
        return (await self.config.get_dynamic_directory(tenant_id, SETTING_KEY)) / Path(stored_name).name
