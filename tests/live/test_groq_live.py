"""Live test: the real judges (two requests each). Run: pytest -m live

The example is made up. It is not one of the replies the judge is measured with.
"""

import pytest

from evaluation.grading import AnswerQuestion
from evaluation.judge import PROVIDERS, JudgeClient, JudgeError, build_prompt, ready
from evaluation.judging import Case

pytestmark = [pytest.mark.live, pytest.mark.anyio]


@pytest.mark.parametrize("name", list(PROVIDERS))
async def test_the_judge_sees_a_wrong_conclusion(name) -> None:
    try:
        provider, key = ready(PROVIDERS[name])
    except JudgeError as error:
        pytest.skip(str(error))
    question = AnswerQuestion("x", "direct", "dev", "Can I swim on Sunday?", ("answer",),
                              "Yes, with a guest ticket.", (), (), ())
    texts = {"pool#0": "The pool is open to members on weekdays. On Sunday it is open to "
                       "everybody who buys a guest ticket."}
    client = JudgeClient(key, provider)
    try:
        for reply, right in (("On Sunday the pool is closed to students.", False),
                             ("Yes, if you buy a guest ticket.", True)):
            case = Case("x", question, reply, ("pool#0",), "real", "rest")
            judged = await client.judge(build_prompt(case, texts))
            print(judged)
            assert judged.verdict["correct"] is right
            assert judged.tokens > 0
    finally:
        await client.close()
