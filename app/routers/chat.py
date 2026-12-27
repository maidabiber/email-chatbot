from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.search import SearchRequest
from app.services.chat_service import generate_answer
from app.services.oauth_session_service import current_user
from app.services.semantic_search import search_passages

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Answer a question using the signed-in user's indexed passages."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = user.id
    db.close()
    search = SearchRequest(question=request.question, account_id=request.account_id, limit=3)
    hits = search_passages(db, user_id, search)
    db.close()  # Do not hold a database connection while the local model runs.
    return generate_answer(request.question, hits)
