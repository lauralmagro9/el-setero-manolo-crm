"""Endpoint of the dashboard."""

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .... import schemas as s
from ...services import analytics as analytics_svc
from ...services import dashboard as svc
from ..deps import get_db

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/sales", response_model=s.SalesSummaryOut)
def get_sales_summary(db: Session = Depends(get_db)):
    """Return the sales overview of the home screen."""
    return svc.get_sales_summary(db)


@router.get("/analytics", response_model=s.AnalyticsOut)
def get_analytics(start: date | None = None, end: date | None = None, db: Session = Depends(get_db)):
    """Return the figures of the analysis page for a period (default: this year so far)."""
    return analytics_svc.get_analytics(db, start, end)


@router.get("", response_model=s.DashboardOut)
def get_dashboard(db: Session = Depends(get_db)):
    """Return the figures of the home screen."""
    return svc.get_dashboard(db)
