from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.email_account import EmailAccountCreate, EmailAccountResponse
from app.schemas.user import UserCreate, UserResponse, UserUpdate
from app.services.email_account_service import (
    EmailAccountAlreadyExistsError,
    create_email_account,
    get_email_accounts_by_user_id,
)
from app.services.oauth_session_service import protect_google_profile
from app.services.user_service import (
    create_user,
    get_deleted_user_by_id,
    get_user_by_id,
    restore_user,
    soft_delete_user,
    update_user,
)

router = APIRouter(prefix="/users", tags=["Users"])


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED
)
def register_user(
    user_data: UserCreate,
    db: Session = Depends(get_db)
):
    try:
        return create_user(db, user_data)
    except IntegrityError as exc:
        if getattr(exc.orig.diag, "constraint_name", None) == "users_email_key":
            raise HTTPException(
                status_code=409,
                detail="A user with this email already exists."
            ) from exc
        raise


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    user = get_user_by_id(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    return user


@router.patch("/{user_id}", response_model=UserResponse)
def edit_user(
    user_id: int,
    user_data: UserUpdate,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    user = get_user_by_id(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    return update_user(db, user, user_data)


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT
)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    user = get_user_by_id(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    soft_delete_user(db, user)


@router.patch("/{user_id}/restore", response_model=UserResponse)
def restore_deleted_user(
    user_id: int,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    user = get_deleted_user_by_id(db, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="Deleted user not found."
        )

    return restore_user(db, user)


@router.post(
    "/{user_id}/email-accounts",
    response_model=EmailAccountResponse,
    status_code=status.HTTP_201_CREATED
)
def add_email_account(
    user_id: int,
    account_data: EmailAccountCreate,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    try:
        account = create_email_account(db, user_id, account_data)
    except EmailAccountAlreadyExistsError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc)
        ) from exc

    if account is None:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    return account


@router.get(
    "/{user_id}/email-accounts",
    response_model=list[EmailAccountResponse]
)
def list_email_accounts(
    user_id: int,
    db: Session = Depends(get_db),
    _owner: None = Depends(protect_google_profile)
):
    if get_user_by_id(db, user_id) is None:
        raise HTTPException(
            status_code=404,
            detail="User not found."
        )

    return get_email_accounts_by_user_id(db, user_id)
