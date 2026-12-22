from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.gmail import GmailMessage
from app.services.gmail_access import select_account
from app.services.gmail_messages import list_inbox
from app.services.oauth_session_service import current_user

router = APIRouter(prefix="/gmail", tags=["Gmail"])


@router.get("/messages", response_model=list[GmailMessage])
def get_messages(
    response: Response,
    account_id: int | None = Query(None, gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    account = select_account(db, user.id, account_id)
    encrypted_token = account.encrypted_refresh_token
    db.close()  # Release the database connection before contacting Google.
    return list_inbox(encrypted_token)
