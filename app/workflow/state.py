"""What the workflow knows about one message. Each node adds its part."""

from typing import TypedDict

from app.llm.base import Generation
from app.rag.retrieval import Passage
from app.services.replies import Answer, Failure
from app.workflow.intent import Intent


class State(TypedDict, total=False):
    message_type: str  # Input.
    text: str | None  # Input.
    question: str  # validate: the cleaned text, only if it deserves more work.
    intent: Intent  # classify
    passages: list[Passage]  # retrieve
    prompt: str  # prepare
    generation: Generation  # generate
    answer: Answer  # read_answer
    reply_text: str  # Whichever node ends the run. Missing: send nothing.
    failure: Failure  # on_failure
