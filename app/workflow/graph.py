"""The workflow: which step follows which.

    validate ─► classify ─► retrieve ─► prepare ─► generate ─► check ─► respond
        │           │                                  ▲          │          │
        │           │                                  └── once ──┘          ▼ if rejected twice
        │           ├─► escalate (wants a human)                          escalate
        │           ├─► refuse (a question, but a daily limit is reached)
        │           ├─► erase (confirmed: delete my data)
        │           └─► reply_directly (greeting, thanks, privacy, delete my data?)
        └─► end (fixed reply, or none)

It only decides what to say, whether a person must help and whether to delete the
user's data. The inbox does it, delivers the reply, and handles duplicates and crashes. If a node raises,
`_on_failure` ends the run with an honest reply.
"""

import logging
import time
from collections.abc import Sequence
from typing import Literal, Protocol

import langsmith
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph

from app.llm.base import LanguageModel, LLMError
from app.rag.grounding import Draft, check
from app.rag.prompt import SYSTEM_INSTRUCTION, add_correction, build_prompt
from app.rag.retrieval import Passage
from app.rag.retriever import KnowledgeBaseEmpty
from app.services import replies
from app.services.history import Context
from app.services.replies import Answer, Failure, Reply
from app.workflow.intent import accepts_offer, classify, confirms_deletion
from app.workflow.state import State

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # Each one costs a chat call.
# The longest path has 10 steps. LangGraph's own limit is about 10,000.
MAX_STEPS = 15
# Measured in 2.4: with one, "And Saturday?" after "And on Sunday?" loses its subject.
SEARCHED_TURNS = 2

_ANSWER_SCHEMA = Draft.model_json_schema()

_DIRECT_REPLIES = {
    "greeting": replies.GREETING,
    "thanks": replies.YOU_ARE_WELCOME,
    "privacy": replies.PRIVACY,
    "delete_request": replies.CONFIRM_DELETION,
}


class PassageFinder(Protocol):
    async def find(self, question: str, earlier: Sequence[str] = ()) -> list[Passage]: ...


class Workflow:
    """Without an LLM and retriever it still greets, but can't answer questions."""

    def __init__(self, llm: LanguageModel | None, retriever: PassageFinder | None) -> None:
        self._llm = llm
        self._retriever = retriever
        # LangGraph includes a client that uploads every run, with its text, if an
        # environment variable says so. Users' questions must not go there.
        langsmith.configure(enabled=False)

        graph = StateGraph(State)
        graph.set_node_defaults(error_handler=self._on_failure)
        graph.add_node("validate", self._validate)
        graph.add_node("classify", self._classify)
        graph.add_node("reply_directly", self._reply_directly)
        graph.add_node("escalate", self._escalate)
        graph.add_node("refuse", self._refuse)
        graph.add_node("erase", self._erase)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("prepare", self._prepare)
        graph.add_node("generate", self._generate)
        graph.add_node("check", self._check)
        graph.add_node("respond", self._respond)

        graph.add_edge(START, "validate")
        graph.add_conditional_edges("validate", _after_validate)
        graph.add_conditional_edges("classify", _after_classify)
        graph.add_edge("reply_directly", END)
        graph.add_edge("refuse", END)
        graph.add_edge("erase", END)
        graph.add_edge("retrieve", "prepare")
        graph.add_edge("prepare", "generate")
        graph.add_edge("generate", "check")
        graph.add_conditional_edges("check", _after_check)
        graph.add_conditional_edges("respond", _after_respond)
        graph.add_edge("escalate", END)
        self.graph = graph.compile()

    async def reply(
        self, message_type: str, text: str | None, context: Context = Context()
    ) -> Reply | None:
        """The reply, or None for messages that need none (such as reactions)."""
        started = time.perf_counter()
        state: State = {}
        steps_ms: dict[str, int] = {}
        step_started = started
        # "values" is the whole state, "updates" names the node that just finished.
        async for mode, data in self.graph.astream(
            {"message_type": message_type, "text": text, "context": context},
            {"recursion_limit": MAX_STEPS},
            stream_mode=["values", "updates"],
        ):
            if mode == "values":
                state = data
                continue
            now = time.perf_counter()
            for node in data:
                steps_ms[node] = steps_ms.get(node, 0) + round((now - step_started) * 1000)
            step_started = now
        duration_ms = round((time.perf_counter() - started) * 1000)
        _log(state, duration_ms, steps_ms)
        if "reply_text" not in state:
            return None
        answer = state.get("answer")
        return Reply(
            state["reply_text"],
            intent=state.get("intent"),
            answer=answer,
            failure=state.get("failure"),
            duration_ms=duration_ms,
            escalation=state.get("escalation"),
            offer_human=answer is not None and answer.verdict.result in ("partial", "not_found"),
            erase=state.get("erase", False),
            limited=state.get("limited"),
        )

    # --- Nodes: each returns only the fields it adds. LangGraph silently drops
    # --- fields that State doesn't declare.

    async def _validate(self, state: State) -> State:
        if state["message_type"] in replies.MEDIA_TYPES:
            return {"reply_text": replies.TEXT_ONLY_NOTICE}
        question = (state["text"] or "").strip()
        if state["message_type"] != "text" or not question:
            return {}
        if question.split()[0] == "/start":  # Sent when a user opens a Telegram bot.
            return {"reply_text": replies.WELCOME}
        if len(question) > replies.MAX_QUESTION_CHARACTERS:
            return {"reply_text": replies.TOO_LONG}
        return {"question": question}

    async def _classify(self, state: State) -> State:
        if state["context"].human_offered and accepts_offer(state["question"]):
            return {"intent": "human_request"}
        if state["context"].deletion_asked and confirms_deletion(state["question"]):
            return {"intent": "delete_confirmed"}
        return {"intent": classify(state["question"])}

    async def _reply_directly(self, state: State) -> State:
        return {"reply_text": _DIRECT_REPLIES[state["intent"]]}

    async def _escalate(self, state: State) -> State:
        """Only a wish. The inbox saves the case and tells the user if that worked."""
        if state["intent"] == "human_request":
            return {"escalation": "user_request", "reply_text": ""}
        return {"escalation": "unconfirmed"}

    async def _erase(self, state: State) -> State:
        """Only a wish, like `_escalate`. The rules reach this step, never the model."""
        return {"erase": True, "reply_text": ""}

    async def _refuse(self, state: State) -> State:
        """Before anything that costs quota."""
        limit = state["context"].limit
        text = replies.LIMIT_NOTICES[limit.kind] if limit.notify else ""
        return {"limited": limit.kind, "reply_text": text}

    async def _retrieve(self, state: State) -> State:
        if self._retriever is None:
            raise LLMError("GEMINI_API_KEY is not set.")
        earlier = [turn.question for turn in state["context"].turns[-SEARCHED_TURNS:]]
        return {"passages": await self._retriever.find(state["question"], earlier)}

    async def _prepare(self, state: State) -> State:
        turns = state["context"].turns
        return {"prompt": build_prompt(state["question"], state["passages"], turns)}

    async def _generate(self, state: State) -> State:
        prompt = state["prompt"]
        if "verdict" in state:  # The first answer was rejected.
            prompt = add_correction(prompt, state["verdict"].problem)
        generation = await self._llm.generate(SYSTEM_INSTRUCTION, prompt, schema=_ANSWER_SCHEMA)
        return {"generations": [generation]}

    async def _check(self, state: State) -> State:
        raw = state["generations"][-1].text
        # Numbers the user wrote may be repeated. Our own earlier replies prove nothing.
        asked = " ".join([*(turn.question for turn in state["context"].turns), state["question"]])
        verdict = check(raw, asked, state["passages"])
        if verdict.result == "rejected":
            logger.warning("answer_rejected", extra={"problem": verdict.problem})
        return {"verdict": verdict}

    async def _respond(self, state: State) -> State:
        verdict = state["verdict"]
        answer = Answer(verdict, state["passages"], state["generations"], self._llm.chat_model)
        if verdict.result == "not_found":
            text = replies.NOT_FOUND
        elif verdict.result == "rejected":
            text = replies.UNCONFIRMED
        else:
            label = "Source" if len(verdict.sources) == 1 else "Sources"
            parts = [verdict.text, f"{label}: {', '.join(verdict.sources)}"]
            if verdict.result == "partial":
                parts.insert(1, replies.PARTIAL_NOTE)
            text = "\n\n".join(parts)
        return {"answer": answer, "reply_text": text}

    async def _on_failure(self, state: State, error: NodeError) -> State:
        """Ends the run. `state` holds what the earlier nodes wrote."""
        cause = error.error
        if isinstance(cause, LLMError | KnowledgeBaseEmpty):
            failure = Failure(str(cause), getattr(cause, "code", None))
        else:
            # The message could hold private details, so keep only the type.
            failure = Failure(f"Answering failed ({type(cause).__name__}).")
        logger.error(
            "answering_failed",
            extra={"node": error.node, "reason": failure.reason, "error_code": failure.code},
        )
        return {"reply_text": replies.UNAVAILABLE, "failure": failure}


def _after_validate(state: State) -> Literal["classify", "__end__"]:
    return "classify" if "question" in state else END


def _after_check(state: State) -> Literal["generate", "respond"]:
    rejected = state["verdict"].result == "rejected"
    return "generate" if rejected and len(state["generations"]) < MAX_ATTEMPTS else "respond"


def _after_respond(state: State) -> Literal["escalate", "__end__"]:
    return "escalate" if state["verdict"].result == "rejected" else END


def _after_classify(
    state: State,
) -> Literal["escalate", "erase", "reply_directly", "refuse", "retrieve"]:
    if state["intent"] == "human_request":
        return "escalate"
    if state["intent"] == "delete_confirmed":
        return "erase"
    if state["intent"] in _DIRECT_REPLIES:
        return "reply_directly"
    return "refuse" if state["context"].limit else "retrieve"


def _log(state: State, duration_ms: int, steps_ms: dict[str, int]) -> None:
    details = {"intent": state.get("intent"), "duration_ms": duration_ms, "steps_ms": steps_ms}
    if escalation := state.get("escalation"):
        details["escalation"] = escalation
    if answer := state.get("answer"):
        details |= {
            "result": answer.verdict.result,
            "problem": answer.verdict.problem,
            "attempts": len(answer.generations),
            "earlier_questions": len(state["context"].turns),
            "best_score": round(answer.passages[0].score, 4) if answer.passages else None,
            "input_tokens": sum(item.input_tokens for item in answer.generations),
            "output_tokens": sum(item.output_tokens for item in answer.generations),
        }
    logger.info("workflow_finished", extra=details)
