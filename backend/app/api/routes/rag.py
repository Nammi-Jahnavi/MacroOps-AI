
from fastapi import APIRouter, Depends, HTTPException
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.gemini_service import GeminiServiceError
from app.services.rag_service import (
    OperationalDataRetrievalError,
    answer_operations_question,
)


router = APIRouter(
    prefix="/api/rag",
    tags=["RAG Assistant"],
)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "hi", "te"] = "en"

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Question cannot be empty.")

        return value


@router.post("/ask")
def ask_question(
    request: QuestionRequest,
    db: Session = Depends(get_db),
):
    try:
        answer = answer_operations_question(
            question=request.question,
            db=db,
            language=request.language,
        )
    except OperationalDataRetrievalError as error:
        raise HTTPException(
            status_code=503,
            detail=(
                "Operational records could not be retrieved right now. "
                "Please try again later."
            ),
        ) from error
    except GeminiServiceError as error:
        raise HTTPException(
            status_code=502,
            detail=f"AI response generation failed: {error}",
        ) from error

    return {
        "question": request.question,
        "language": request.language,
        "answer": answer,
    }
