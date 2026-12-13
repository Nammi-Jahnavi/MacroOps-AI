from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.frontline import (
    FrontlineQuestionRequest,
    FrontlineQuestionResponse,
)
from app.services.frontline_service import (
    FrontlineNotFoundError,
    FrontlineRetrievalError,
    answer_frontline_question,
)
from app.services.gemini_service import GeminiServiceError


router = APIRouter(prefix="/api/frontline", tags=["Frontline Assistant"])


@router.post("/ask", response_model=FrontlineQuestionResponse)
def ask_frontline(
    request: FrontlineQuestionRequest,
    db: Session = Depends(get_db),
):
    try:
        result = answer_frontline_question(
            question=request.question.strip(),
            language=request.language,
            order_id=request.order_id,
            order_number=request.order_number.strip()
            if request.order_number
            else None,
            exception_id=request.exception_id,
            db=db,
        )
    except FrontlineNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except FrontlineRetrievalError as error:
        raise HTTPException(
            status_code=503,
            detail="Operational records could not be retrieved right now.",
        ) from error
    except GeminiServiceError as error:
        raise HTTPException(
            status_code=502,
            detail="AI response generation failed.",
        ) from error

    return {
        "question": request.question.strip(),
        "language": request.language,
        **result,
    }
