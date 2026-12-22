from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.email_message import EmailMessageResponse
from app.services.email_storage import list_saved_messages
from app.services.oauth_session_service import current_user

router = APIRouter(prefix="/emails", tags=["Emails"])


@router.get("", response_model=list[EmailMessageResponse])
def list_emails(
    response: Response,
    q: str | None = Query(None, max_length=200, pattern=r"\S"),
    account_id: int | None = Query(None, gt=0),
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Search saved previews from the signed-in user's accounts, newest first."""
    response.headers["Cache-Control"] = "private, no-store"
    return list_saved_messages(
        db,
        user_id=user.id,
        account_id=account_id,
        search=q.strip() if q else None,
        limit=limit,
        offset=offset,
    )
