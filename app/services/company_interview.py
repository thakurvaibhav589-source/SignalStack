"""Deterministic, answer-led company interview workflow."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Company, CompanyInterview, InterviewResponse, InterviewResponseHistory


@dataclass(frozen=True)
class InterviewQuestion:
    key: str
    prompt: str
    order: int
    confidential: bool = False


BASE_QUESTIONS = (
    InterviewQuestion(
        "company_overview",
        "How would you describe the company and the problem it works to solve?",
        0,
    ),
    InterviewQuestion(
        "offerings",
        "What products or services does the company provide, and which are most important today?",
        1,
    ),
    InterviewQuestion(
        "customers",
        "Which customer groups does the company serve, and what needs do they bring?",
        2,
    ),
    InterviewQuestion(
        "value_proposition",
        "What do customers value most about choosing the company?",
        3,
    ),
    InterviewQuestion(
        "business_model",
        "At a high level, how does the company create and capture value? Skip any confidential details.",
        4,
        confidential=True,
    ),
    InterviewQuestion(
        "markets",
        "Which markets or regions are important to the company today?",
        5,
    ),
    InterviewQuestion(
        "alternatives",
        "What alternatives do customers consider, and how does the company compare?",
        6,
    ),
    InterviewQuestion(
        "success_measures",
        "Which outcomes or measures best show that the company is succeeding?",
        7,
    ),
    InterviewQuestion(
        "challenges",
        "What are the company’s main challenges or constraints right now? Skip sensitive details.",
        8,
        confidential=True,
    ),
    InterviewQuestion(
        "priorities",
        "What are the company’s most important priorities over the next 6–12 months?",
        9,
    ),
)

FOLLOW_UP_PROMPTS = {
    "company_overview": "Which part of that problem is most important for the company to address?",
    "offerings": "Which offering is most important to customers, and why?",
    "customers": "What is one example of a need these customers bring?",
    "value_proposition": "What is one example that illustrates this value for a customer?",
    "business_model": "What high-level part of the value-creation model can you share? Skip confidential details.",
    "markets": "Which factor makes that market or region important?",
    "alternatives": "What is the most important factor customers use when comparing alternatives?",
    "success_measures": "Which measure is most useful for making a near-term decision?",
    "challenges": "What non-sensitive context would help explain this challenge?",
    "priorities": "What would be a useful sign of progress on this priority?",
}


def _clean_context(value: str | None, limit: int = 240) -> str | None:
    if not value:
        return None
    normalized = " ".join(value.split())
    return normalized[:limit] or None


def company_question_set(company: Company) -> tuple[InterviewQuestion, ...]:
    """Build ten answer prompts using only details actually stored for a company."""
    facts = {fact.field_name: fact for fact in company.profile_facts}

    def context_value(direct: str | None, names: tuple[str, ...]) -> tuple[str | None, str | None]:
        manual = _clean_context(direct)
        if manual:
            return manual, "company details"
        for name in names:
            fact = facts.get(name)
            value = _clean_context(fact.value if fact else None)
            if value:
                label = "verified website research" if fact.status == "verified" else "unverified website research notes"
                return value, label
        return None, None

    services, services_label = context_value(
        company.products_and_services,
        ("products_and_services", "products_services", "services"),
    )
    customers, customers_label = context_value(
        company.target_customers,
        ("target_customer_segments", "target_customers", "customer_segments"),
    )
    regions, regions_label = context_value(
        company.geographic_presence,
        ("geographic_presence", "regions", "markets"),
    )
    industry, industry_label = context_value(company.industry, ("industry",))
    description, description_label = context_value(company.description, ("description",))

    prompts = {question.key: question.prompt for question in BASE_QUESTIONS}
    if description:
        prompts["company_overview"] = (
            f"The {description_label} for {company.name} says: ‘{description}’. "
            "How would you describe the company’s work and the problem it solves?"
        )
    elif company.name:
        prompts["company_overview"] = (
            f"How would you describe {company.name}, the problem it works to solve, "
            "and what a new customer should understand first?"
        )
    if services:
        prompts["offerings"] = (
            f"The {services_label} list these products and services: ‘{services}’. "
            "Which are current priorities, and is anything missing or no longer offered?"
        )
    if customers:
        prompts["customers"] = (
            f"The {customers_label} identify these target customers: ‘{customers}’. "
            "Which groups does the company serve today, and what needs do they bring?"
        )
    if industry:
        prompts["value_proposition"] = (
            f"With the company’s {industry_label} recorded as ‘{industry}’, "
            "what do customers value most about choosing it?"
        )
    if regions:
        prompts["markets"] = (
            f"The {regions_label} list these regions: ‘{regions}’. "
            "Where does the company currently operate, and which regions matter most?"
        )
    return tuple(
        InterviewQuestion(
            key=question.key,
            prompt=prompts[question.key],
            order=question.order,
            confidential=question.confidential,
        )
        for question in BASE_QUESTIONS
    )


def serialize_company_questions(company: Company) -> str:
    """Snapshot the context-aware interview prompts so later edits do not alter history."""
    return json.dumps(
        [
            {
                "key": question.key,
                "prompt": question.prompt,
                "order": question.order,
                "confidential": question.confidential,
            }
            for question in company_question_set(company)
        ],
        ensure_ascii=False,
    )


def questions_for_interview(interview: CompanyInterview) -> tuple[InterviewQuestion, ...]:
    """Return a saved question snapshot, or the legacy base set for old interviews."""
    if not interview.question_set_json:
        return BASE_QUESTIONS
    try:
        values = json.loads(interview.question_set_json)
        questions = tuple(InterviewQuestion(**item) for item in values)
        if len(questions) == 10 and [q.order for q in questions] == list(range(10)):
            return questions
    except (TypeError, ValueError, json.JSONDecodeError):
        pass
    return BASE_QUESTIONS

CONFIDENTIAL_MARKERS = (
    "confidential",
    "prefer not to say",
    "prefer not to share",
    "cannot disclose",
    "can't disclose",
)
UNKNOWN_MARKERS = ("don't know", "do not know", "not sure", "unknown")


class InterviewWorkflowError(Exception):
    """Expected invalid transition in an interview session."""


def current_question(interview: CompanyInterview) -> dict | None:
    questions = questions_for_interview(interview)
    if interview.status == "completed":
        return None
    if interview.pending_follow_up_question:
        parent = next(
            (q for q in questions if q.order == interview.current_question_index),
            None,
        )
        return {
            "key": interview.pending_follow_up_key,
            "prompt": interview.pending_follow_up_question,
            "order": interview.current_question_index,
            "type": "follow_up",
            "confidential": parent.confidential if parent else False,
        }
    if interview.current_question_index >= len(questions):
        return None
    question = questions[interview.current_question_index]
    return {
        "key": question.key,
        "prompt": question.prompt,
        "order": question.order,
        "type": "base",
        "confidential": question.confidential,
    }


def response_is_confidential_or_unknown(answer: str) -> bool:
    normalized = answer.casefold()
    return any(marker in normalized for marker in (*CONFIDENTIAL_MARKERS, *UNKNOWN_MARKERS))


def response_status(answer: str, skip: bool = False) -> str:
    if skip:
        return "skipped"
    normalized = answer.casefold()
    if any(marker in normalized for marker in CONFIDENTIAL_MARKERS):
        return "confidential"
    if any(marker in normalized for marker in UNKNOWN_MARKERS):
        return "unknown"
    return "answered"


def record_response(
    session: Session,
    interview: CompanyInterview,
    *,
    answer: str,
    skip: bool,
    request_follow_up: bool,
) -> InterviewResponse:
    question = current_question(interview)
    questions = questions_for_interview(interview)
    if question is None:
        raise InterviewWorkflowError("This interview is already complete.")
    if request_follow_up and (skip or question["type"] != "base"):
        raise InterviewWorkflowError(
            "Follow-ups can only be requested with an answered base question."
        )

    response = InterviewResponse(
        company_id=interview.company_id,
        interview_id=interview.id,
        question_key=question["key"],
        question_order=question["order"],
        sequence_number=interview.next_sequence_number,
        response_type=question["type"],
        response_status=response_status(answer, skip),
        parent_response_id=(
            interview.pending_follow_up_for_response_id
            if question["type"] == "follow_up"
            else None
        ),
        question=question["prompt"],
        answer="" if skip else answer.strip(),
    )
    interview.responses.append(response)
    session.add(response)
    session.flush()
    interview.next_sequence_number += 1

    if question["type"] == "follow_up":
        interview.pending_follow_up_key = None
        interview.pending_follow_up_question = None
        interview.pending_follow_up_for_response_id = None
        interview.current_question_index += 1
    elif (
        request_follow_up
        and not response_is_confidential_or_unknown(answer)
        and question["key"] in FOLLOW_UP_PROMPTS
    ):
        # The follow-up is explicitly requested by the respondent and selected
        # from a fixed prompt for this question; no answer or business fact is generated.
        interview.pending_follow_up_key = f"{question['key']}_follow_up"
        interview.pending_follow_up_question = FOLLOW_UP_PROMPTS[question["key"]]
        interview.pending_follow_up_for_response_id = response.id
    else:
        interview.current_question_index += 1

    _refresh_status(interview, len(questions))
    session.flush()
    return response


def edit_response(
    session: Session,
    interview: CompanyInterview,
    response: InterviewResponse,
    *,
    answer: str,
    skip: bool,
) -> InterviewResponse:
    if response.interview_id != interview.id:
        raise InterviewWorkflowError("The response does not belong to this interview.")
    prior_answer = response.answer
    prior_status = response.response_status
    next_answer = "" if skip else answer.strip()
    next_status = response_status(answer, skip)
    if prior_answer != next_answer or prior_status != next_status:
        response.history.append(
            InterviewResponseHistory(
                response_id=response.id,
                answer=prior_answer,
                response_status=prior_status,
            )
        )
        response.answer = next_answer
        response.response_status = next_status

    if (
        interview.pending_follow_up_for_response_id == response.id
        and (skip or response_is_confidential_or_unknown(next_answer))
    ):
        interview.pending_follow_up_key = None
        interview.pending_follow_up_question = None
        interview.pending_follow_up_for_response_id = None
        interview.current_question_index += 1
        _refresh_status(interview, len(questions_for_interview(interview)))

    session.flush()
    return response


def _refresh_status(interview: CompanyInterview, total_questions: int) -> None:
    if (
        interview.current_question_index >= total_questions
        and not interview.pending_follow_up_question
    ):
        interview.status = "completed"
        interview.completed_at = datetime.now(timezone.utc)
    else:
        interview.status = "in_progress"
        interview.completed_at = None


def load_interview(session: Session, company_id: int, interview_id: int) -> CompanyInterview | None:
    return session.scalar(
        select(CompanyInterview)
        .options(
            selectinload(CompanyInterview.responses).selectinload(
                InterviewResponse.history
            )
        )
        .where(
            CompanyInterview.id == interview_id,
            CompanyInterview.company_id == company_id,
        )
    )
