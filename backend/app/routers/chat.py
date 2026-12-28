from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.chat import (
    ChatRequest, ConversationDetail, ConversationRename, ConversationSummary, SavedChatResponse,
)
from app.schemas.search import SearchRequest
from app.services.chat_service import generate_answer
from app.services.conversation_memory import recent_context
from app.services.conversation_service import (
    delete_conversation, get_conversation, list_conversations, rename_conversation, save_turn,
)
from app.services.oauth_session_service import current_user
from app.services.semantic_search import search_passages

router = APIRouter()


@router.get("/conversations", response_model=list[ConversationSummary])
def conversations(
    response: Response,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """List the signed-in user's conversations by most recent activity."""
    response.headers["Cache-Control"] = "private, no-store"
    return list_conversations(db, user_id=user.id, limit=limit, offset=offset)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation_detail(
    conversation_id: int,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Read a saved conversation with messages and citations in their original order."""
    response.headers["Cache-Control"] = "private, no-store"
    return get_conversation(db, user_id=user.id, conversation_id=conversation_id)


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename_chat(
    conversation_id: int,
    request: ConversationRename,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Change the title of a conversation owned by the signed-in user."""
    response.headers["Cache-Control"] = "private, no-store"
    return rename_conversation(
        db, user_id=user.id, conversation_id=conversation_id, title=request.title
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_chat(
    conversation_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Remove a conversation from the signed-in user's history."""
    delete_conversation(db, user_id=user.id, conversation_id=conversation_id)
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.post("/chat", response_model=SavedChatResponse)
def chat(
    request: ChatRequest,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Answer and save a question. Omit conversation_id to start a new conversation."""
    response.headers["Cache-Control"] = "private, no-store"
    user_id = user.id
    history = []
    if request.conversation_id is not None:
        history = recent_context(
            db, user_id=user_id, conversation_id=request.conversation_id,
            account_id=request.account_id,
        )
    db.close()
    search = SearchRequest(question=request.question, account_id=request.account_id, limit=3)
    hits = search_passages(db, user_id, search)
    recent_hits = []
    if history:
        # Only carry forward questions about the last cited email, not earlier topics.
        db.close()
        ids = history[-1].email_ids
        context = " ".join(turn.question for turn in history if turn.email_ids == ids)
        recent_hits = search_passages(
            db, user_id, search.model_copy(update={"limit": 2}),
            email_ids=ids, context=context,
        )
    db.close()  # Release the connection before calling the model.
    answer = generate_answer(request.question, hits, recent_hits=recent_hits)
    conversation_id = save_turn(
        db, user_id=user_id, conversation_id=request.conversation_id,
        question=request.question, response=answer,
    )
    return SavedChatResponse(
        conversation_id=conversation_id, answer=answer.answer, sources=answer.sources
    )
