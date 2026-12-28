"""Live test: the real judge (one or two Groq requests). Run: pytest -m live

The example is made up. It is not one of the replies the judge is measured with.
"""

import pytest

from evaluation.grading import AnswerQuestion
from evaluation.judge import MODEL, Groq, JudgeSettings, build_prompt
from evaluation.judging import Case

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_the_judge_sees_a_wrong_conclusion() -> None:
    key = JudgeSettings().groq_api_key
    if key is None:
        pytest.skip("GROQ_API_KEY is not set")
    question = AnswerQuestion("x", "direct", "dev", "Can I swim on Sunday?", ("answer",),
                              "Yes, with a guest ticket.", (), (), ())
    texts = {"pool#0": "The pool is open to members on weekdays. On Sunday it is open to "
                       "everybody who buys a guest ticket."}
    groq = Groq(key.get_secret_value().strip(), MODEL)
    try:
        for reply, right in (("On Sunday the pool is closed to students.", False),
                             ("Yes, if you buy a guest ticket.", True)):
            case = Case("x", question, reply, ("pool#0",), "real", "rest")
            judged = await groq.judge(build_prompt(case, texts))
            print(judged)
            assert judged.verdict["correct"] is right
            assert judged.tokens > 0
    finally:
        await groq.close()
