"""What the workflow knows about one message. Each node adds its part."""

from operator import add
from typing import Annotated, TypedDict

from app.llm.base import Generation
from app.rag.grounding import Verdict
from app.rag.retrieval import Passage
from app.services.history import Context, LimitKind
from app.services.replies import Answer, EscalationReason, Failure
from app.workflow.intent import Intent


class State(TypedDict, total=False):
    message_type: str  # Input.
    text: str | None  # Input.
    context: Context  # Input: what the same user said just before.
    question: str  # validate: the cleaned text, only if it deserves more work.
    intent: Intent  # classify
    passages: list[Passage]  # retrieve
    prompt: str  # prepare
    # `add` is a reducer: a second attempt is appended, not put in place of the first.
    generations: Annotated[list[Generation], add]  # generate
    verdict: Verdict  # check
    answer: Answer  # respond
    escalation: EscalationReason  # escalate
    limited: LimitKind  # refuse
    erase: bool  # erase
    reply_text: str  # Whichever node ends the run. Missing: send nothing.
    failure: Failure  # on_failure
