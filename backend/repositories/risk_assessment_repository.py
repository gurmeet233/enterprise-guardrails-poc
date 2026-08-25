"""Repository for `RiskAssessment` rows."""

from backend.models.orm import RiskAssessment
from backend.repositories.base import BaseRepository


class RiskAssessmentRepository(BaseRepository[RiskAssessment]):
    model = RiskAssessment
