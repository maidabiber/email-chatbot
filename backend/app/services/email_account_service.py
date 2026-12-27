from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.email_account import EmailAccount
from app.schemas.email_account import EmailAccountCreate
from app.services.user_service import get_user_by_id


class EmailAccountAlreadyExistsError(Exception):
    pass


def create_email_account(
    db: Session,
    user_id: int,
    account_data: EmailAccountCreate
) -> EmailAccount | None:
    user = get_user_by_id(db, user_id)
    if user is None:
        return None

    account = EmailAccount(
        user=user,
        email_address=account_data.email_address,
        provider=account_data.provider
    )

    try:
        db.add(account)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(exc.orig.diag, "constraint_name", None)
        if constraint == "email_accounts_email_address_key":
            raise EmailAccountAlreadyExistsError(
                "This email address is already linked."
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(account)
    return account


def get_email_accounts_by_user_id(
    db: Session,
    user_id: int
) -> list[EmailAccount]:
    statement = select(EmailAccount).where(
        EmailAccount.user_id == user_id
    ).order_by(EmailAccount.id)

    return list(db.scalars(statement))
