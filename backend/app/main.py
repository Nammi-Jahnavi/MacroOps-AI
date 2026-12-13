from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.sla import router as sla_router
from app.api.routes.exceptions import router as exceptions_router
from app.api.routes.rag import router as rag_router
from app.api.routes.learning_progress import router as learning_progress_router

from app.api.routes.learning_resources import router as learning_resources_router
from app.api.routes.system import router as system_router

from app.api.routes.customer_interactions import (
    router as customer_interactions_router,
)

from app.api.routes.safety_scenarios import (
    router as safety_scenarios_router,
)

from app.api.routes.partner_learning_profiles import (
    router as partner_learning_profiles_router,
)

from app.api.routes.learning_recommendations import (
    router as learning_recommendations_router,
)
from app.api.routes.partner_wellbeing import (
    router as partner_wellbeing_router,
)
from app.api.routes.frontline import router as frontline_router
from app.api.routes.delivery_management import (
    router as delivery_management_router,
)
from app.api.routes.operations import router as operations_router

app = FastAPI(
    title="MacroOps AI",
    description="Fulfillment and Last-Mile Operations Intelligence Platform",
    version="1.0.0",
)



app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def home() -> dict[str, str]:
    return {
        "message": "Welcome to MacroOps AI",
        "status": "Backend is running",
    }


app.include_router(system_router)
app.include_router(dashboard_router)
app.include_router(sla_router)
app.include_router(exceptions_router)
app.include_router(rag_router)
app.include_router(learning_resources_router)
app.include_router(partner_learning_profiles_router)
app.include_router(learning_progress_router)
app.include_router(learning_recommendations_router)
app.include_router(safety_scenarios_router)
app.include_router(customer_interactions_router)
app.include_router(partner_wellbeing_router)
app.include_router(frontline_router)
app.include_router(delivery_management_router)
app.include_router(operations_router)