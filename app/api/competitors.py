"""CRUD API for evidence-backed company competitor profiles."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import CompetitorProfile
from app.schemas.competitor import (
    CompetitorProfileCreate, CompetitorProfileRead, CompetitorProfileUpdate,
)
from app.services.competitor_profiles import (
    CompetitorProfileDuplicateError, CompetitorProfileMissingError,
    create_competitor, get_competitor, list_competitors, update_competitor,
)
from app.services.source_management import CompanyMissingError

router = APIRouter(prefix="/companies/{company_id}/competitors", tags=["competitors"])


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=404, detail="Company or competitor profile not found.")


@router.get("", response_model=list[CompetitorProfileRead])
def get_competitors(company_id: int, session: Session = Depends(get_db)):
    try:
        return list_competitors(session, company_id)
    except CompanyMissingError as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load competitor profiles.") from exc


@router.post("", response_model=CompetitorProfileRead, status_code=status.HTTP_201_CREATED)
def add_competitor(
    company_id: int, payload: CompetitorProfileCreate, session: Session = Depends(get_db)
):
    try:
        profile = create_competitor(
            session, company_id, payload.model_dump(mode="json", exclude={"evidence"}) | {
                "evidence": [item.model_dump(mode="json") for item in payload.evidence]
            }
        )
        session.commit()
        return get_competitor(session, company_id, profile.id)
    except CompanyMissingError as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except CompetitorProfileDuplicateError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="This competitor website is already tracked for the company.") from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save competitor profile.") from exc


@router.get("/{profile_id}", response_model=CompetitorProfileRead)
def get_competitor_details(company_id: int, profile_id: int, session: Session = Depends(get_db)):
    try:
        return get_competitor(session, company_id, profile_id)
    except (CompanyMissingError, CompetitorProfileMissingError) as exc:
        raise _not_found(exc) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="Could not load competitor profile.") from exc


@router.patch("/{profile_id}", response_model=CompetitorProfileRead)
def patch_competitor(
    company_id: int, profile_id: int, payload: CompetitorProfileUpdate,
    session: Session = Depends(get_db),
):
    try:
        profile = get_competitor(session, company_id, profile_id)
        updates = payload.model_dump(exclude_unset=True, mode="json")
        if "evidence" in updates and updates["evidence"] is None:
            updates["evidence"] = []
        update_competitor(session, profile, updates)
        session.commit()
        return get_competitor(session, company_id, profile_id)
    except (CompanyMissingError, CompetitorProfileMissingError) as exc:
        session.rollback()
        raise _not_found(exc) from exc
    except CompetitorProfileDuplicateError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="This competitor website is already tracked for the company.") from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not update competitor profile.") from exc
