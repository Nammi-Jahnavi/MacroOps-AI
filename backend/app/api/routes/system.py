from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "healthy"}


@router.get("/api/info")
def project_info() -> dict[str, str]:
    return {
        "name": "MacroOps AI",
        "description": "Fulfillment and Last-Mile Operations Intelligence Platform",
        "version": "1.0.0",
    }
