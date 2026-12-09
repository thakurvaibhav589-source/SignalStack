"""REST endpoints for company-scoped adaptive interviews."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.models import Company, CompanyInterview, InterviewResponse
from app.schemas.interview import (
    InterviewAnswerEdit,
    InterviewAnswerSubmit,
    InterviewCreatedRead,
    InterviewProgressRead,
    InterviewQuestionRead,
    InterviewRead,
    InterviewResponseRead,
)
from app.services.company_interview import (
    BASE_QUESTIONS,
    InterviewWorkflowError,
    current_question,
    edit_response,
    load_interview,
    questions_for_interview,
    record_response,
    serialize_company_questions,
)


router = APIRouter(prefix="/companies/{company_id}/interviews", tags=["company interviews"])


def _to_read(interview: CompanyInterview) -> InterviewRead:
    total_questions = len(questions_for_interview(interview))
    base_responses = [
        response
        for response in interview.responses
        if response.response_type == "base"
    ]
    answered = sum(response.response_status == "answered" for response in base_responses)
    skipped = sum(response.response_status == "skipped" for response in base_responses)
    confidential = sum(response.response_status == "confidential" for response in base_responses)
    unknown = sum(response.response_status == "unknown" for response in base_responses)
    completed = len(base_responses)
    current = current_question(interview)
    return InterviewRead(
        id=interview.id,
        company_id=interview.company_id,
        status=interview.status,
        progress=InterviewProgressRead(
            completed_questions=completed,
            total_questions=total_questions,
            answered_questions=answered,
            skipped_questions=skipped,
            confidential_questions=confidential,
            unknown_questions=unknown,
            follow_up_count=sum(
                response.response_type == "follow_up"
                for response in interview.responses
            ),
            percent_complete=round(completed * 100 / total_questions),
        ),
        current_question=InterviewQuestionRead(**current) if current else None,
        responses=[InterviewResponseRead.model_validate(r) for r in interview.responses],
        created_at=interview.created_at,
        updated_at=interview.updated_at,
        completed_at=interview.completed_at,
    )


def _get_company(session: Session, company_id: int) -> Company:
    company = session.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    return company


@router.post("", response_model=InterviewCreatedRead, status_code=status.HTTP_201_CREATED)
def create_interview(company_id: int, session: Session = Depends(get_db)) -> InterviewRead:
    company = session.scalar(
        select(Company)
        .options(selectinload(Company.profile_facts))
        .where(Company.id == company_id)
    )
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found.")
    interview = CompanyInterview(
        company_id=company_id,
        question_set_json=serialize_company_questions(company),
    )
    session.add(interview)
    try:
        session.commit()
        loaded = load_interview(session, company_id, interview.id)
        if loaded is None:
            raise HTTPException(status_code=500, detail="Could not load the new interview.")
        return _to_read(loaded)
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not create the interview.") from exc


@router.get("", response_model=list[InterviewRead])
def list_interviews(company_id: int, session: Session = Depends(get_db)) -> list[InterviewRead]:
    _get_company(session, company_id)
    interviews = session.scalars(
        select(CompanyInterview)
        .options(selectinload(CompanyInterview.responses).selectinload(InterviewResponse.history))
        .where(CompanyInterview.company_id == company_id)
        .order_by(CompanyInterview.created_at.desc())
    ).all()
    return [_to_read(interview) for interview in interviews]


@router.get("/{interview_id}", response_model=InterviewRead)
def get_interview(
    company_id: int, interview_id: int, session: Session = Depends(get_db)
) -> InterviewRead:
    interview = load_interview(session, company_id, interview_id)
    if interview is None:
        raise HTTPException(status_code=404, detail="Interview not found for this company.")
    return _to_read(interview)


@router.post("/{interview_id}/answers", response_model=InterviewRead)
def submit_answer(
    company_id: int,
    interview_id: int,
    payload: InterviewAnswerSubmit,
    session: Session = Depends(get_db),
) -> InterviewRead:
    interview = load_interview(session, company_id, interview_id)
    if interview is None:
        raise HTTPException(status_code=404, detail="Interview not found for this company.")
    try:
        record_response(
            session,
            interview,
            answer=payload.answer or "",
            skip=payload.skip,
            request_follow_up=payload.request_follow_up,
        )
        session.commit()
        refreshed = load_interview(session, company_id, interview_id)
        if refreshed is None:
            raise HTTPException(status_code=500, detail="Could not reload the interview.")
        return _to_read(refreshed)
    except InterviewWorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not save the interview response.") from exc


@router.patch("/{interview_id}/answers/{response_id}", response_model=InterviewRead)
def update_answer(
    company_id: int,
    interview_id: int,
    response_id: int,
    payload: InterviewAnswerEdit,
    session: Session = Depends(get_db),
) -> InterviewRead:
    interview = load_interview(session, company_id, interview_id)
    if interview is None:
        raise HTTPException(status_code=404, detail="Interview not found for this company.")
    response = next((r for r in interview.responses if r.id == response_id), None)
    if response is None:
        raise HTTPException(status_code=404, detail="Interview response not found.")
    try:
        edit_response(
            session,
            interview,
            response,
            answer=payload.answer or "",
            skip=payload.skip,
        )
        session.commit()
        refreshed = load_interview(session, company_id, interview_id)
        if refreshed is None:
            raise HTTPException(status_code=500, detail="Could not reload the interview.")
        return _to_read(refreshed)
    except InterviewWorkflowError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail="Could not update the interview response.") from exc
