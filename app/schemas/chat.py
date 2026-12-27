from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1000)
    account_id: int | None = Field(default=None, gt=0)


class Citation(BaseModel):
    email_id: int
    subject: str
    part_id: str | None
    filename: str | None
    page: int | None
    quote: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[Citation]
