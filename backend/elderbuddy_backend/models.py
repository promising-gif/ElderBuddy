from typing import Any, Optional

from pydantic import BaseModel, Field

from .config import DEMO_USER_ID


class ChatRequest(BaseModel):
    user_id: str = Field(default_factory=lambda: DEMO_USER_ID)
    session_id: Optional[str] = None
    text: str = Field(min_length=1, max_length=2000)
    draft_id: Optional[str] = None


class ReminderDraft(BaseModel):
    title: str
    remind_at: str
    repeat_rule: str = "none"


class ChatResponse(BaseModel):
    intent: str
    reply: str
    action_status: str
    confirmation_required: bool = False
    data: dict[str, Any] = Field(default_factory=dict)
    request_id: Optional[str] = None


class ReminderIn(BaseModel):
    title: str = Field(min_length=1)
    remind_at: str = Field(min_length=1)
    repeat_rule: str = "none"


class ReminderUpdate(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = None
    remind_at: Optional[str] = None

class ConfirmRequest(BaseModel):
    draft_id: str = Field(min_length=1)


class MemoryIn(BaseModel):
    content: str = Field(min_length=1)
    source: str = "chat"
