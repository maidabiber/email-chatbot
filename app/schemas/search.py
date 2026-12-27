from pydantic import BaseModel, ConfigDict, Field

from app.schemas.email_message import TextChunk


class SearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)
    account_id: int | None = Field(default=None, gt=0)


class SearchHit(TextChunk):
    subject: str
    filename: str | None
    score: float
