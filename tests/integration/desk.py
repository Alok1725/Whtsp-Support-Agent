"""A bot with one channel and a real database, for tests of whole conversations."""

from datetime import UTC, datetime

from sqlalchemy import select, text

from app.database.models import Escalation
from app.messaging import MockSender
from app.services.escalations import Escalations
from app.services.inbox import Inbox
from app.services.limits import Limiter, Limits
from app.telegram.updates import TelegramMessage
from app.workflow.graph import Workflow
from tests.fakes import NOTHING_FOUND, FakeLLM, FakeRetriever

NOW = datetime(2026, 12, 27, tzinfo=UTC)


class Desk:
    """A bot with one channel, and what the staff can do."""

    def __init__(self, sessions, sender: MockSender | None = None, answers: tuple[str, ...] = (NOTHING_FOUND,),
                 llm: FakeLLM | None = None, limits: Limits = Limits()):
        self.sessions = sessions
        self.sender = sender or MockSender()
        self.llm, self.retriever = llm or FakeLLM(*answers), FakeRetriever()
        self.escalations = Escalations(sessions, {"telegram": self.sender})
        self.inbox = Inbox(sessions, {"telegram": self.sender},
                           Workflow(self.llm, self.retriever), self.escalations, Limiter(sessions, limits))
        self.count = 0

    async def receive(self, content: str, user: str = "1") -> int:
        self.count += 1
        message = TelegramMessage(f"{user}:{self.count}", user, "text", content, NOW)
        [message_id] = await self.inbox.store("telegram", [message])
        return message_id

    async def say(self, content: str, user: str = "1") -> str:
        """Send a message to the bot; return its reply."""
        await self.inbox.process_all([await self.receive(content, user)])
        return self.sender.sent[-1].text

    async def cases(self) -> list[Escalation]:
        async with self.sessions() as session:
            return list(await session.scalars(select(Escalation).order_by(Escalation.id)))

    async def run_sql(self, statement: str) -> None:
        async with self.sessions.begin() as session:
            await session.execute(text(statement))
