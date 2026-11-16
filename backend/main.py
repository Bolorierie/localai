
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
from .tools import TOOLS, execute_tool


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
    # Ensure status column exists in messages table for existing databases
    with engine.begin() as conn:
        cursor = conn.exec_driver_sql("PRAGMA table_info(messages);")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "status" not in columns:
            conn.exec_driver_sql("ALTER TABLE messages ADD COLUMN status VARCHAR(20) DEFAULT 'success';")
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
    # 1. Verify that the conversation exists.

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

    # 2. Save the user's message BEFORE calling Ollama.

    user_message = Message(
        conversation_id=conversation_id,
        role="user",
        content=data.content,
    )

    session.add(user_message)
    session.commit()
    session.refresh(user_message)

    # 3. Retrieve the complete conversation history.

    history_stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    )

    history = session.execute(history_stmt).scalars().all()

    ollama_messages = [
        {
            "role": message.role,
            "content": message.content,
        }
        for message in history
    ]

    # 4. Send conversation history to Ollama (with tool calling enabled).

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            system_instruction = (
                "You are an autonomous AI assistant running LOCALLY on the user's personal Windows PC (you are NOT in the cloud). "
                "You have real, active access to local system tools and files through function calling. "
                "NEVER claim you are in the cloud, and NEVER claim you cannot access or modify local files or run commands. "
                "When asked to read, write, or edit files, use read_file, write_file, or edit_file. "
                "When asked to run terminal or PowerShell commands, use run_command. "
                "When asked to organize, clean, or sort downloads, use organize_downloads or undo_organize. "
                "When asked to sort photos, use sort_photos. "
                "When asked to find duplicates or large disk-consuming files, use find_duplicate_files or find_large_files. "
                "Always respond in the same language as the user's latest message (English for English, Mongolian for Mongolian)."
            )

            request_messages = [
                {"role": "system", "content": system_instruction},
                *ollama_messages,
            ]

            response = await client.post(
                "http://127.0.0.1:11434/api/chat",
                json={
                    "model": "qwen3:4b",
                    "messages": request_messages,
                    "tools": TOOLS,
                    "stream": False,
                },
            )

            response.raise_for_status()

            result = response.json()
            message_obj = result.get("message", {})
            tool_calls = message_obj.get("tool_calls", [])

            if tool_calls:
                # Execute tool requested by the model
                tool_call = tool_calls[0]
                tool_name = tool_call.get("function", {}).get("name", "")
                tool_args = tool_call.get("function", {}).get("arguments", {})

                tool_output = execute_tool(tool_name, tool_args)

                # Feed the tool output back to Ollama for natural conversational response
                followup_messages = [
                    *request_messages,
                    message_obj,
                    {
                        "role": "tool",
                        "content": tool_output,
                    },
                ]

                followup_resp = await client.post(
                    "http://127.0.0.1:11434/api/chat",
                    json={
                        "model": "qwen3:4b",
                        "messages": followup_messages,
                        "stream": False,
                    },
                )
                followup_resp.raise_for_status()
                assistant_content = followup_resp.json().get("message", {}).get("content", "")

                if not assistant_content or not assistant_content.strip():
                    assistant_content = tool_output
            else:
                assistant_content = message_obj.get("content", "")

            if not isinstance(assistant_content, str) or not assistant_content.strip():
                raise ValueError("Invalid assistant response")

    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ollama request timed out",
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not connect to Ollama",
        )

    except httpx.HTTPStatusError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Ollama returned an unsuccessful response",
        )

    except (ValueError, KeyError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid response received from Ollama",
        )

    # 5. Save the assistant's response.

    assistant_message = Message(
        conversation_id=conversation_id,
        role="assistant",
        content=assistant_content,
    )

    session.add(assistant_message)
    session.commit()
    session.refresh(assistant_message)

    return assistant_message


# --------------------------------------------------
# GET /health
# Basic application health check.
# --------------------------------------------------

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "model": "qwen3:4b",
    }
