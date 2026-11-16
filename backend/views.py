from contextlib import asynccontextmanager
from collections.abc import Iterator

import httpx
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .database import engine, Base
from .models import Conversation, Message
from .schemas import (
    ConversationCreate,
    ConversationResponse,
    MessageCreate,
    MessageResponse,
)


# --------------------------------------------------
# Database configuration
# --------------------------------------------------

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def get_session() -> Iterator[Session]:
    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()


# --------------------------------------------------
# Application lifecycle
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create database tables when the application starts.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Local AI Assistant",
    version="1.0.0",
    lifespan=lifespan,
)


# --------------------------------------------------
# CORS configuration
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------
# GET /conversations
# List all conversations, newest first.
# --------------------------------------------------

@app.get(
    "/conversations",
    response_model=list[ConversationResponse],
)
def get_conversations(
    session: Session = Depends(get_session),
):
    stmt = (
        select(Conversation)
        .order_by(Conversation.created_at.desc())
    )

    return session.execute(stmt).scalars().all()


# --------------------------------------------------
# POST /conversations
# Create a new conversation.
# --------------------------------------------------

@app.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    data: ConversationCreate,
    session: Session = Depends(get_session),
):
    conversation = Conversation(name=data.name)

    session.add(conversation)
    session.commit()
    session.refresh(conversation)

    return conversation


# --------------------------------------------------
# GET /conversations/{conversation_id}/messages
# Retrieve conversation history, oldest first.
# --------------------------------------------------

@app.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[MessageResponse],
)
def get_messages(
    conversation_id: int,
    session: Session = Depends(get_session),
):
    conversation_stmt = select(Conversation).where(
        Conversation.id == conversation_id
    )

    conversation = session.execute(
        conversation_stmt
    ).scalar_one_or_none()

    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    messages_stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    )

    return session.execute(messages_stmt).scalars().all()


# --------------------------------------------------
# POST /conversations/{conversation_id}/messages
# Save user message, call Ollama, save assistant reply.
# --------------------------------------------------

@app.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageResponse,
)
async def create_message(
    conversation_id: int,
    data: MessageCreate,
    session: Session = Depends(get_session),
):
    # 1. Verify conversation exists
    conversation_stmt = select(Conversation).where(
        Conversation.id == conversation_id
    )
    conversation = session.execute(conversation_stmt).scalar_one_or_none()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # 2. Create USER MESSAGE (NO COMMIT YET)
    user_message = Message(
        conversation_id=conversation_id,
        role="user",
        content=data.content,
        status="pending"  # Critical: initial state
    )
    session.add(user_message)

    try:
        # 3. Build prompt and call Ollama
        prompt = f"User: {data.content}\n\nAssistant:"
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "http://ollama:11434/api/generate",
                json={"prompt": prompt, "stream": False}
            )
        response_data = response.json()
        assistant_message = response_data["response"].strip()

        # 4. ADD ASSISTANT MESSAGE & UPDATE STATUS
        assistant_message_obj = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=assistant_message,
            created_at=datetime.utcnow()
        )
        session.add(assistant_message_obj)
        session.commit()  # COMMIT AFTER FULL PROCESS

        # 5. FINALIZE USER MESSAGE STATUS
        user_message.status = "success"
        session.commit()  # Final commit (atomic)

        return assistant_message_obj

    except Exception as e:
        # 6. HANDLE ERROR: SET STATUS TO "FAILED"
        user_message.status = "failed"
        session.commit()  # Commit error state
        raise HTTPException(
            status_code=500,
            detail=f"Ollama processing failed: {str(e)}"
        )