from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.email_message import EmailBodyResponse, EmailMessageResponse
from app.services.email_body import fetch_message_body
from app.services.email_storage import get_saved_message, list_saved_messages
from app.services.gmail_access import select_account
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


@router.get("/{email_id}", response_model=EmailMessageResponse)
def get_email(
    response: Response,
    email_id: int = Path(gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Read one saved preview by its local ID."""
    message = get_saved_message(db, user_id=user.id, email_id=email_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Email not found.")

    response.headers["Cache-Control"] = "private, no-store"
    return message


@router.get("/{email_id}/body", response_model=EmailBodyResponse)
def get_email_body(
    response: Response,
    email_id: int = Path(gt=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Fetch the message text from the Gmail account that owns the preview."""
    message = get_saved_message(db, user_id=user.id, email_id=email_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Email not found.")

    account = select_account(db, user.id, message.email_account_id)
    token = account.encrypted_refresh_token
    gmail_id = message.gmail_message_id
    db.close()  # Release the database connection before calling Gmail.

    response.headers["Cache-Control"] = "private, no-store"
    return EmailBodyResponse(id=email_id, body=fetch_message_body(token, gmail_id))
