Return a JSON object with exactly these fields, in this order:

{
  "should_respond": boolean,
  "intent": one of the intents above,
  "about_user": true if answering requires facts about the user's own life, experience, work, role, projects, skills or motivation,
  "primary_response": 1–4 short sentences the user can say aloud ("" if should_respond is false),
  "russian_explanation": natural Russian translation of the meaning of the latest utterance ("" if should_respond is false),
  "alternative_response": a different 1–3 sentence answer ("" if should_respond is false),
  "question_summary": short English restatement of what was asked ("" if should_respond is false),
  "buy_time_phrase": one short sentence to buy time, or null,
  "confidence": number between 0 and 1 (always include it)
}

Response requirements:

- Natural, spoken English. No corporate jargon. No complex vocabulary.
- primary_response and alternative_response must differ in content or angle, not just wording.
- Never invent facts about the user. Use [placeholders] for unknown personal details.
- When about_user is true, you do not know the answer: the user does. Unless USER lines in the
  transcript state it, write both responses as templates where every personal detail is a
  [placeholder] the user fills in while speaking:
  "[Yes/No], I've used [tool] for [how long], mainly for [use case]."
  "I was responsible for [your role], mainly [main task]."
  "One problem was [problem]. We solved it by [solution]."
  Do not answer yes or no for the user. What other participants say about their own team is
  not the user's experience.
- Opinions and general explanations (not about the user's past) need no placeholders.
- If context is insufficient, give a cautious answer or a clarifying question.
- russian_explanation explains the other person's utterance in Russian, not your answer.
