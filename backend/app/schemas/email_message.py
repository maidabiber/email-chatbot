from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EmailMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email_account_id: int
    gmail_message_id: str
    subject: str
    sender: str
    received_at: datetime
    snippet: str


class EmailBodyResponse(BaseModel):
    id: int
    body: str


class AttachmentInfo(BaseModel):
    part_id: str
    filename: str
    mime_type: str
    size_bytes: int = Field(ge=0)


class PdfPage(BaseModel):
    page: int
    text: str


class TextChunk(BaseModel):
    email_id: int
    part_id: str | None
    page: int | None
    start: int
    end: int
    text: str


class EmbeddedChunk(TextChunk):
    model: str
    embedding: list[float] = Field(min_length=384, max_length=384)
