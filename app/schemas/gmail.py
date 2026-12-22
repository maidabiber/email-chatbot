from datetime import datetime

from pydantic import BaseModel


class GmailMessage(BaseModel):
    id: str
    subject: str
    sender: str
    date: datetime
    snippet: str
