"""Contrato compartilhado entre o produtor de eventos, API e consumidores."""

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def safe_identifier(value: str) -> str:
    # IDs também são usados como nomes de arquivos: regras iguais em Windows e Linux.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value):
        raise ValueError("ID deve ter 1 a 128 caracteres alfanuméricos, hífen ou underscore")
    if value.upper() in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *[f"COM{i}" for i in range(10)],
        *[f"LPT{i}" for i in range(10)],
    }:
        raise ValueError("ID reservado pelo sistema operacional")
    return value


Identifier = Annotated[str, AfterValidator(safe_identifier)]


class State(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chat_id: Identifier
    request_id: Identifier
    user_id: Identifier
    message_id: Identifier
    state: State = State.RUNNING
    stage: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProgressEvent(EventInput):
    event_id: str
    cursor: int
    sequence: int
    created_at: datetime


class EventPage(BaseModel):
    events: list[ProgressEvent]
    next_cursor: int
    has_more: bool


class RequestProgress(BaseModel):
    request_id: str
    chat_id: str
    user_id: str
    message_id: str
    state: State
    stage: str
    description: str
    sequence: int
    updated_at: datetime
    event_count: int


class Acknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consumer_id: Identifier
    cursor: int = Field(ge=0)


class DemoInput(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"chat_id": "chat-teste", "user_id": "user-teste", "message_id": "message-teste"}
            ]
        },
    )
    chat_id: Identifier
    user_id: Identifier
    message_id: Identifier


class DemoStarted(BaseModel):
    request_id: str
    chat_id: str
    state: State = State.RUNNING
    duration_seconds: int = 300
    interval_seconds: int = 60
    progress_path: str
    events_path: str
