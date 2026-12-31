# Evaluation report: which search gives the best replies?

_Milestone 4.3. Method and rules written on 2026-12-29, before the first question was asked._

**Result:** Hybrid search gave 2 wrong replies of 80, the bot's vector search 6. That meets the rule fixed in advance, so the bot now uses hybrid search. **But it didn't win by finding better passages.** Both searches found all the evidence. The whole difference is two questions, on which our own answer check rejected correct answers; hybrid search happened to avoid most of these rejections. The check was repaired after this comparison, so the two are probably equal now. That hasn't been measured.

## Question

The bot finds passages with vector search and gives the best five to the language model. Would hybrid search (vector and full-text, fused) give students better replies? Is full-text search alone enough? And was it right to go from three to five passages?

An earlier comparison looked only at the passages a search finds ([ADR-017](DECISIONS.md)). This one looks at what the user reads.

## Method

- **Questions:** 40 of the 80 labelled questions in `evaluation/answer_questions.json`. A person checked them before their first use. They were held back: every choice (chunk size, weights of the hybrid search, prompt, five passages) was made with other questions. Types: 5 direct, 5 in everyday wording, 5 with codes or typing errors, 4 with several parts, 4 needing two documents, 4 vague, 5 without an answer in the documents, 3 off-topic, 3 misleading, 2 asking for a person.
- **Documents:** 12 fictional college documents, 69 chunks of 80 words.
- **Versions:** the same bot, prompt, model and answer check. Only the search differs: vector, hybrid and full-text with five passages, and vector with three.
- **Runs:** two, because the model doesn't always say the same.
- **Order:** each question goes to all four versions directly after one another, with another version first each time. So the time of day affects all of them equally.
- **Shared replies:** versions that find the same passages in the same order would send the same prompt. It is sent once per run, and the reply counts for each of them, with the time it took. This saves quota, and chance can't make a difference where the search made none.

### How a reply is graded

1. **Rules** compare the behaviour (answer, refuse, pass on to a person) and the required facts with the labels. Exact and repeatable, but blind to a wrong conclusion.
2. **An LLM judge** (`gpt-oss-120b` at Groq; the bot uses Gemini) reads each different answer: grounded in the passages, nothing wrong, every part addressed? In its test it caught 10 of 10 bad replies and raised 1 false alarm. Here it only flags. First the same model at Cloudflare was planned; the change was made before any verdict was seen, and one judge read all 105 different answers.
3. **A person** grades every flagged reply that the rules accept, mixed with 10 others, without being told which are which or which version they come from. The person's grade counts.

A reply is **wrong** if the rules or the person reject it. The same words in reply to the same question always get the same grade.

### Decision rule, fixed in advance

Another version replaces today's only if it has fewer wrong replies in **both** runs, at least **three fewer** in total, no more false answers and no more false refusals. Otherwise nothing changes.

## Numbers

Written by `python -m evaluation.searches report`, not by hand.

<!-- numbers -->
**Result: rules and person together**

| | Vector, 5 passages (the bot before) | Hybrid, 5 passages | Full-text, 5 passages | Vector, 3 passages |
|---|---|---|---|---|
| **Wrong replies, of 80** | **6** | **2** | **8** | **6** |
| Run 1, run 2 | 3, 3 | 1, 1 | 4, 4 | 3, 3 |
| Questions right in both runs (95% interval) | 37 of 40 (80% to 97%) | 39 of 40 (87% to 100%) | 35 of 40 (74% to 95%) | 37 of 40 (80% to 97%) |

**Exact measurements: no LLM and no person involved**

| | Vector, 5 passages (the bot before) | Hybrid, 5 passages | Full-text, 5 passages | Vector, 3 passages |
|---|---|---|---|---|
| Correct by the rules, run 1, run 2 | 37, 37 | 39, 39 | 37, 36 | 38, 38 |
| False answers (should have refused) | 0 | 0 | 0 | 0 |
| False refusals (should have answered) | 4 | 0 | 3 | 0 |
| Passed on to a person when asked | 2 of 4 | 2 of 4 | 2 of 4 | 2 of 4 |
| Required facts given | 66 of 72 | 72 of 72 | 64 of 72 | 70 of 72 |
| Hit rate: some evidence among the passages | 1.00 | 1.00 | 0.92 | 1.00 |
| Recall: share of the evidence found | 1.00 | 1.00 | 0.92 | 0.98 |
| Mean reciprocal rank | 0.96 | 0.94 | 0.75 | 0.96 |
| Time per reply: median, 90% within, longest | 1.6, 3.6, 63.2 s | 1.6, 3.3, 33.3 s | 1.1, 2.1, 39.3 s | 1.6, 3.7, 62.7 s |
| Replies over 20 s | 5 of 78 | 4 of 78 | 3 of 78 | 5 of 78 |
| Search with embedding, median | 470 ms | 471 ms | 7 ms | 471 ms |
| Tokens per reply | 908 | 895 | 850 | 643 |
| Second attempts, API errors | 4, 0 | 2, 0 | 2, 0 | 1, 0 |

**Judged: by the LLM, or by the person where they graded**

| | Vector, 5 passages (the bot before) | Hybrid, 5 passages | Full-text, 5 passages | Vector, 3 passages |
|---|---|---|---|---|
| Grounded in the passages | 52 of 52 | 58 of 58 | 54 of 55 | 58 of 58 |
| Nothing wrong or misleading | 52 of 52 | 58 of 58 | 54 of 55 | 58 of 58 |
| Every part addressed | 52 of 52 | 58 of 58 | 53 of 55 | 56 of 58 |

**Against the bot before, question by question**

| | Better on | Worse on | Sign test, p | Rule |
|---|---|---|---|---|
| Hybrid, 5 passages | 2 | 0 | 0.50 | met |
| Full-text, 5 passages | 2 | 4 | 0.69 | not met: not fewer wrong replies in both runs; wrong replies: 8 against 6, not at least 3 fewer |
| Vector, 3 passages | 1 | 1 | 1.00 | not met: not fewer wrong replies in both runs; wrong replies: 6 against 6, not at least 3 fewer |
<!-- /numbers -->

- **Hit rate, recall and reciprocal rank** count the labelled evidence among the passages a version was given, for questions that need an answer. Vague questions are left out: they have no single right evidence.
- **Sign test:** how often chance alone would give a difference at least this large, counting each question once. Below 0.05 is the usual limit.

## What the numbers mean

### Why hybrid search had fewer wrong replies

Two questions make the whole difference: when the pre-placement talks begin, and what the need-based scholarship covers. The bot with vector search refused both, in both runs, **although the right passages were there**. For the scholarship, both searches even found the same five passages; only two of them were in another order.

The cause is a flaw in the bot's answer check:

1. Neighbouring chunks overlap by 20 words. So a sentence can be cut off at the start of one passage and complete in another: `S1` begins with "talks begin in the last week of July", `S2` holds "Pre-placement talks begin in the last week of July".
2. The model copies the complete sentence word for word, but names the passage with the cut one.
3. The check looks for the quote only in the passage that was named. It finds nothing there, rejects the correct answer, and after a second try the bot refuses.

To see how stable this is, both questions were asked five more times with each search on 2026-12-30. This came after the result and is no part of the decision:

| Refused, of 5 | Vector | Hybrid |
|---|---|---|
| Pre-placement talks | 3 | 1 |
| Scholarship | 5 | 0 |

In every rejected reply the quote was correct and stood complete in another of the five passages. So hybrid search makes the flaw rarer here, but doesn't remove it. With one of the two questions less, it would not have met the rule.

### The other answers

- **Three or five passages:** a tie, 6 wrong each. Three miss a detail or half of an answer, five suffer from the flaw above. This neither confirms nor refutes the change to five.
- **Full-text search alone** is not enough: 8 wrong, and evidence found for 92%. It finds nothing for a typing error ("libary timings"), and it ranked one needed passage too low.
- **"This is not helping. Give me a human."** was not recognised as a request for a person by any version. That is a gap in the rules for intents and has nothing to do with the search.

### How sure is this?

- Two questions better and none worse is no proof: p = 0.50.
- The person overruled the judge on 4 of 15 replies. Three of them are vague ("When does it close?"): the judge insisted on the hostel gates, the person accepted the library or the registration, as the labels do. **With the judge's verdicts instead, hybrid search would have 4 wrong replies against 6 and would miss the rule.**
- The fourth, which only concerns full-text search, is probably too strict: the documents support the reply. Counted as correct, full-text search would have 7 wrong replies instead of 8.

### What follows

- The bot uses hybrid search for questions on their own: the rule was fixed to be followed, no question got worse, and it costs about 2 ms and no quota.
- **Follow-ups keep vector search.** This test contained none. In a separate check of the passages, hybrid search lost the evidence after 6 of 56 changes of topic, vector search after none; both found it for 5 of 5 follow-ups.
- **The check was repaired on the same day ([ADR-022](DECISIONS.md)).** Overlapping neighbours are now read as one text. All 32 replies recorded in the repetition above pass, and both questions were answered in 12 of 12 new tries, 6 with each search. On the 40 development questions the bot had 39 correct replies, no false answers and no false refusals (one run). All numbers in the tables were measured **before** the repair.
- Next: compare vector and hybrid search again, on new questions.

## Limits

- **40 questions are few.** The intervals above are wide, and small differences mean nothing.
- **One author** wrote the documents and the questions. Real students ask differently, and a real college has more and messier documents, where full-text or hybrid search may help more.
- **The judge can be wrong.** It misses what it doesn't notice, and models can have the same blind spots. The unflagged replies in the review check this only on a small sample.
- **One person graded**, and people make mistakes too. Pressing "more passages" on the screen shows whether there are three or five.
- **The two runs are not independent:** they ask the same questions.
- **Times** include Google's free tier with its delays. They compare the versions, and don't predict production.
- The questions are now used up. The next decision needs new ones.

## Repeat it

```powershell
docker compose up -d --wait db
python -m scripts.ingest
python -m evaluation.searches ask       # about 300 Gemini calls; continues where it stopped
python -m evaluation.searches judge     # needs GROQ_API_KEY; free quota: 100 replies a day
python -m evaluation.searches review    # a person grades
python -m evaluation.searches report    # tables above, searches.json, searches.csv
```

Finished steps are only shown again. All replies are in `evaluation/results/answers-*-test*.json`; `searches.csv` has one line per reply.

# Earlier measurements

The steps before the comparison above. Each table describes the bot as it was then.

### Measuring the search alone (3.1 to 3.3)

`evaluation/retrieval_questions.json` holds 44 labelled questions of six types, each with the exact evidence it needs. These commands score a search on the development half. They need the database and ingested documents, and make no chat calls:

```powershell
python -m evaluation.retrieval                    # vector search
python -m evaluation.retrieval --search keyword   # full-text search
python -m evaluation.retrieval --search hybrid    # both, fused
```

Hit@3 counts questions with at least one needed piece of evidence in the first three passages; Recall@3 is the share of all needed pieces. Each half has 19 answerable questions, over 69 chunks:

| Search | Hit@3, development half | Hit@3, held-back half | Recall@3, development half | Recall@3, held-back half |
|---|---|---|---|---|
| **Vector** | 17/19 | 19/19 | 0.87 | **1.00** |
| Full-text | 15/19 | 14/19 | 0.71 | 0.71 |
| Hybrid (weighted RRF) | 18/19 | 19/19 | 0.89 | 0.97 |

The hybrid variant was chosen on the development half. The rule for using it was fixed before the held-back half was opened: a higher Recall@3 there. It was not met. Over all 38 questions both have a Recall@3 of 0.93 and win two questions each against the other. The set is small and self-written, and vector search was already perfect on the held-back half, so it could show no gain. The replies were compared later, [with another result](#what-the-numbers-mean).

### Measuring the replies (4.1)

`evaluation/answer_questions.json` holds 80 questions of ten types, checked by a person before the first run: facts, everyday wording, codes and typing errors, two documents, vague, unanswerable, off-topic and misleading ones. The bot's real workflow answers them, with the five best passages for the model, and rules grade the behaviour and the required facts:

```powershell
python -m evaluation.answers                   # the bot; about 40 chat calls; continues where it stopped
python -m evaluation.answers --search vector   # vector search, as in the table
```

| Development half, 40 questions, two runs | |
|---|---|
| Correct | **38 and 39 of 40** |
| Answered although it should have refused | 0 of 8 |
| Refused although it should have answered | 0 of 25 |
| Time per reply | median 3.8 and 3.1 s; 9 of 76 took over 30 s (repaired in 6.1) |

With 40 self-written questions the 95% interval is about 83-99%. All replies are in `evaluation/results/`.

### Does the reply mean the right thing?

Rules can't see a wrong conclusion drawn from a right fact. For that, a second model from another provider (`openai/gpt-oss-120b` at Groq) judges the saved replies: grounded in the passages, correct, complete? The judge itself was tested first. A person graded 40 replies without being told which 20 were broken on purpose, and half of the 40 were kept for the test:

| Test half, 20 replies | Bad replies caught | False alarms | Cohen's kappa |
|---|---|---|---|
| **LLM judge** | 10 of 10 | 1 of 10 | 0.90 |
| Rules alone | 4 of 10 | 0 of 10 | 0.40 |

In that milestone (4.2, three passages per question), the judge found nothing wrong with 36 of the bot's 38 different answers, and it found a wrong conclusion that the rules had accepted. Limits: 20 test replies (10 of 10 has a 95% interval of about 72-100%), one person, and errors written by the author.

```powershell
python -m evaluation.human        # a person grades the replies
python -m evaluation.judge test   # needs GROQ_API_KEY; a finished run is only shown again
```

The bot itself never calls the judge.

### Three passages or five?

Two of the new questions failed with three passages because their evidence was in fourth place. So the bot was measured with three and five passages on the same 64 questions, 24 of them new, twice each. Rules graded every reply, a judge flagged suspicious ones, and a person decided about the flagged ones without knowing which they were. The rule for switching was fixed before five passages were measured:

| 128 replies each, vector search | 3 passages | 5 passages (used now) |
|---|---|---|
| **Something wrong** | 10 | **6** |
| in 48 replies to the 24 new questions | 7 | 1 |
| in 80 replies to the 40 development questions | 3 | 5 |
| Refused although the documents have the answer | 2 | 0 |
| Tokens per reply | 636 | 888 |

**This is a close result, not a proof.** Five passages find what three miss, but twice they mixed up similar courses in vague questions. Nearly identical replies sometimes got different verdicts. The person corrected three of 16 grades, two of them after seeing the result; as first graded it was 10 against 7. On the 40 held-back questions it was a tie, 6 wrong each. Two changes of the prompt were measured first. The rules saw no difference, so the prompt stayed as it was; later the judge found that one of them repaired a dropped condition in one question, which is worth another test.

```powershell
python -m evaluation.compare passages --judge cloudflare   # shows the saved comparison
```
