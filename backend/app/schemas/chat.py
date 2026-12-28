from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ConversationRename(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00\r\n]+$")


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    updated_at: datetime


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    conversation_id: int | None = Field(default=None, gt=0, strict=True)
    account_id: int | None = Field(default=None, gt=0)


class Citation(BaseModel):
    email_id: int
    subject: str
    part_id: str | None
    filename: str | None
    page: int | None
    quote: str


class SavedMessage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    role: str
    content: str
    sources: list[Citation]


class ConversationDetail(ConversationSummary):
    messages: list[SavedMessage]


class ChatResponse(BaseModel):
    answer: str
    sources: list[Citation]


class SavedChatResponse(ChatResponse):
    conversation_id: int
