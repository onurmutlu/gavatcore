from infrastructure.config.logger import get_logger

#!/usr/bin/env python3
"""
🚀 GAVATCORE SaaS API
Production-ready Bot-as-a-Service platform
"""

import os
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import structlog

# Add parent directory to path for GavatCore imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings
from app.database.connection import engine, create_tables
from app.routes import auth, payment, bots, users
from app.core.exceptions import APIException


# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.dev.ConsoleRenderer()
    ],
    wrapper_class=structlog.make_filtering_bound_logger(20),
    context_class=dict,
    logger_factory=structlog.WriteLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger("gavatcore.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan management"""
    # Startup
    logger.info("🚀 Starting GavatCore SaaS API...")
    
    # Create database tables
    await create_tables()
    
    # Initialize services
    # TODO: Initialize Redis, Stripe, etc.
    
    logger.info("✅ GavatCore SaaS API started successfully")
    
    yield
    
    # Shutdown
    logger.info("🛑 Shutting down GavatCore SaaS API...")
    await engine.dispose()


# Create FastAPI app
app = FastAPI(
    title="GavatCore SaaS API",
    description="Bot-as-a-Service platform with Telegram userbot automation",
    version="1.0.0",
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Exception handlers
@app.exception_handler(APIException)
async def api_exception_handler(request: Request, exc: APIException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": True,
            "message": exc.message,
            "code": exc.code,
            "details": exc.details
        }
    )


@app.exception_handler(404)
async def not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={
            "error": True,
            "message": "Endpoint not found",
            "code": "NOT_FOUND"
        }
    )


# Health check endpoint
@app.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "gavatcore-saas-api",
        "version": "1.0.0",
        "environment": settings.ENVIRONMENT
    }


# Root endpoint
@app.get("/")
async def root() -> dict:
    """API root endpoint"""
    return {
        "message": "🔥 GavatCore SaaS API",
        "version": "1.0.0",
        "docs": "/docs" if settings.DEBUG else "Contact support for documentation",
        "status": "operational"
    }


# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(payment.router, prefix="/api/payment", tags=["Payment"])
app.include_router(bots.router, prefix="/api/bots", tags=["Bots"])
app.include_router(users.router, prefix="/api/users", tags=["Users"])

if os.environ.get("ADAPTIVE_API_ENABLED") == "1":
    from app.routes.adaptive import router as adaptive_router
    app.include_router(adaptive_router, prefix="/api")
from app.routes.communication import router as communication_router
app.include_router(communication_router, prefix="/api/analysis", tags=["Analysis"])

from app.routes.panel import router as panel_router
app.include_router(panel_router, prefix="/api/panel", tags=["Panel"])

try:
    from apis.behavioral_analytics_api import behavioral_router
    if behavioral_router:
        app.include_router(behavioral_router, tags=["Behavioral Analytics"])
except Exception as e:
    logger.warning(f"Could not mount behavioral_router in SaaS API: {e}")
panel_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if panel_dist.is_dir():
    app.mount("/panel", StaticFiles(directory=panel_dist, html=True), name="panel")

try:
    from services.lead_agent.web_panel import app as lead_agent_app
    app.mount("/leads", lead_agent_app)
    logger.info("✅ Mounted Showgirl Lead & Sales Agent Panel at /leads")
except Exception as e:
    logger.warning(f"Could not mount lead_agent_app in SaaS API: {e}")


if __name__ == "__main__":
    import uvicorn
    
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG,
        log_level="info"
    ) 
