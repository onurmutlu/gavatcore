"""Showgirl Lead Detection & Sales Agent Package for GavatCore."""
from services.lead_agent.lead_db import LeadDatabase
from services.lead_agent.lead_detector import DetectionResult, ShowgirlLeadDetector
from services.lead_agent.outreach_agent import ShowgirlOutreachAgent

__all__ = [
    "LeadDatabase",
    "ShowgirlLeadDetector",
    "DetectionResult",
    "ShowgirlOutreachAgent",
]
