from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class EmailAccountCreate(BaseModel):
    email_address: EmailStr
    provider: str


class EmailAccountResponse(BaseModel):
    id: int
    user_id: int
    email_address: EmailStr
    provider: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
