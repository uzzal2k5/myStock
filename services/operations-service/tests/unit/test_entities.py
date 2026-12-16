import uuid
from datetime import datetime, timezone

import pytest

from src.domain.entities.meeting import ActionItem, Meeting
from src.domain.entities.task import Task


def test_task_rules():
    t = Task(tenant_id=uuid.uuid4(), title="x", created_by=uuid.uuid4())
    assert t.is_pending
    assert t.update({"assigned_to": uuid.uuid4()}) is True
    assert t.update({"status": "done"}) is False and t.completed_at and not t.is_pending
    with pytest.raises(ValueError):
        t.update({"priority": "urgent!!"})


def test_meeting_to_tasks_is_idempotent():
    m = Meeting(tenant_id=uuid.uuid4(), title="m", scheduled_at=datetime.now(timezone.utc), created_by=uuid.uuid4(),
                action_items=[ActionItem(title="a"), ActionItem(title="b")])
    assert len(m.to_tasks(uuid.uuid4())) == 2
    assert m.to_tasks(uuid.uuid4()) == []


def test_action_item_roundtrip():
    item = ActionItem(title="a", assigned_to=uuid.uuid4(), due_date=datetime(2027, 1, 1, tzinfo=timezone.utc))
    again = ActionItem.from_dict(item.as_dict())
    assert again == item
