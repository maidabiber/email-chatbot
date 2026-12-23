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
