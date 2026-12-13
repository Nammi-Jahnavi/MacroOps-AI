
import logging

from fastapi import HTTPException, status
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.core.config import settings


logger = logging.getLogger(__name__)


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    except SQLAlchemyError as error:
        try:
            db.rollback()
        except SQLAlchemyError as rollback_error:
            logger.error(
                "Database rollback failed (%s).",
                type(rollback_error).__name__,
            )
        logger.error(
            "Database request failed (%s).",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Operational data is temporarily unavailable.",
        ) from None
    finally:
        db.close()
