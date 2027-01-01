"""
FastAPI main application
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, status, Depends, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from datetime import datetime
from typing import List
import logging

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler

from .config import settings
from .security import limiter, verify_api_key
from .models import (
    PredictionRequest,
    PredictionResponse,
    BatchPredictionRequest,
    BatchPredictionResponse,
    ModelInfoResponse,
    HealthResponse,
    PredictionHistoryItem,
)
from .predictor import predictor
from .weather import weather_service, WeatherServiceError
from sqlalchemy.orm import Session
from .database import SessionLocal, engine, Base
from . import db_models
import json

# Create database tables
Base.metadata.create_all(bind=engine)

# Dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager for the FastAPI app"""
    # Startup
    logger.info("Starting up Bangladesh Flood Prediction API...")
    if not settings.API_KEY:
        logger.warning(
            "API_KEY is not set - /predict, /predict/batch, /history and "
            "/weather/* will reject every request until it is configured."
        )
    success = predictor.load_model()
    if success:
        logger.info("Model loaded successfully")
    else:
        logger.error("Failed to load model")

    yield

    # Shutdown
    logger.info("Shutting down Bangladesh Flood Prediction API...")

# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="API for predicting flood risk in Bangladesh using machine learning",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# Rate limiting (per client IP) - see app/security.py
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", tags=["Root"])
async def root():
    """Root endpoint"""
    return {
        "message": "Bangladesh Flood Prediction API",
        "version": settings.APP_VERSION,
        "docs": "/docs",
        "health": "/health"
    }


@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check():
    """Health check endpoint"""
    return HealthResponse(
        status="healthy" if predictor.model_loaded else "unhealthy",
        model_loaded=predictor.model_loaded,
        timestamp=datetime.utcnow().isoformat() + "Z"
    )


@app.get("/model/info", response_model=ModelInfoResponse, tags=["Model"])
async def get_model_info():
    """Get model metadata and feature information"""
    if not predictor.model_loaded:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model not loaded"
        )

    info = predictor.get_model_info()
    return ModelInfoResponse(**info)


@app.post(
    "/predict",
    response_model=PredictionResponse,
    tags=["Prediction"],
    dependencies=[Depends(verify_api_key)],
)
@limiter.limit("20/minute")
async def predict_flood(
    request: Request, payload: PredictionRequest, db: Session = Depends(get_db)
):
    """
    Predict flood risk for a single location

    Returns flood probability, risk level, and confidence score.
    """
    if not predictor.model_loaded:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model not loaded. Please check server logs."
        )

    try:
        prediction = predictor.predict(payload)
    except Exception:
        logger.exception("Prediction failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Prediction failed. Please check your input and try again.",
        )

    logger.info(
        f"Prediction made: probability={prediction.flood_probability:.3f}, risk={prediction.risk_level}"
    )

    # Save to database - a failure here must not fail the prediction itself.
    try:
        db_prediction = db_models.Prediction(
            location=f"{payload.lat:.4f}, {payload.lon:.4f}",
            lat=payload.lat,
            lon=payload.lon,
            risk_level=prediction.risk_level,
            flood_probability=prediction.flood_probability,
            input_data=json.dumps(payload.model_dump())
        )
        db.add(db_prediction)
        db.commit()
    except Exception as e:
        logger.error(f"Failed to save prediction to DB: {e}")

    return prediction


@app.post(
    "/predict/batch",
    response_model=BatchPredictionResponse,
    tags=["Prediction"],
    dependencies=[Depends(verify_api_key)],
)
@limiter.limit("5/minute")
async def predict_flood_batch(request: Request, payload: BatchPredictionRequest):
    """
    Predict flood risk for multiple locations

    Accepts up to 1000 prediction requests in a single batch.
    Returns predictions with summary statistics.
    """
    if not predictor.model_loaded:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model not loaded. Please check server logs."
        )

    try:
        predictions = predictor.predict_batch(payload.predictions)
    except Exception:
        logger.exception("Batch prediction failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Batch prediction failed. Please check your input and try again.",
        )

    total_count = len(predictions)
    high_risk_count = sum(1 for p in predictions if p.risk_level == "High")

    logger.info(f"Batch prediction made: {total_count} locations, {high_risk_count} high-risk")

    return BatchPredictionResponse(
        predictions=predictions,
        total_count=total_count,
        high_risk_count=high_risk_count
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    """Custom HTTP exception handler"""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.__class__.__name__,
            "message": exc.detail,
            "detail": None
        }
    )


@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    """General exception handler"""
    logger.error(f"Unhandled exception: {str(exc)}")
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "InternalServerError",
            "message": "An unexpected error occurred",
            "detail": str(exc) if settings.DEBUG else None
        }
    )


@app.get("/weather/live", dependencies=[Depends(verify_api_key)])
@limiter.limit("30/minute")
async def get_live_weather(request: Request, lat: float, lon: float):
    """Get live weather data for auto-filling the form"""
    try:
        return await weather_service.get_live_weather(lat, lon)
    except WeatherServiceError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.get("/weather/history", dependencies=[Depends(verify_api_key)])
@limiter.limit("30/minute")
async def get_historical_weather(request: Request, lat: float, lon: float):
    """Get historical weather trends"""
    try:
        return await weather_service.get_historical_weather(lat, lon)
    except WeatherServiceError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.get(
    "/history",
    tags=["History"],
    response_model=List[PredictionHistoryItem],
    dependencies=[Depends(verify_api_key)],
)
@limiter.limit("30/minute")
async def get_prediction_history(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Get recent prediction history"""
    return (
        db.query(db_models.Prediction)
        .order_by(db_models.Prediction.timestamp.desc())
        .limit(limit)
        .all()
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG
    )
