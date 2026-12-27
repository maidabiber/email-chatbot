from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate


def get_user_by_email(db: Session, email: str) -> User | None:
    statement = select(User).where(User.email == email)
    return db.scalar(statement)


def create_user(db: Session, user_data: UserCreate) -> User:
    user = User(
        email=user_data.email,
        name=user_data.name
    )

    try:
        db.add(user)
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)

    return user


def get_user_by_id(db: Session, user_id: int) -> User | None:
    statement = select(User).where(
        User.id == user_id,
        User.deleted_at.is_(None)
    )

    return db.scalar(statement)


def get_deleted_user_by_id(db: Session, user_id: int) -> User | None:
    statement = select(User).where(
        User.id == user_id,
        User.deleted_at.is_not(None)
    )

    return db.scalar(statement)


def update_user(
    db: Session,
    user: User,
    user_data: UserUpdate
) -> User:
    user.name = user_data.name

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)

    return user


def soft_delete_user(db: Session, user: User) -> None:
    user.deleted_at = datetime.now(timezone.utc)

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def restore_user(db: Session, user: User) -> User:
    user.deleted_at = None

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)

    return user
