Return a JSON object with exactly these fields, in this order:

{
  "should_respond": boolean,
  "intent": one of the intents above,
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
- If context is insufficient, give a cautious answer or a clarifying question.
- russian_explanation explains the other person's utterance in Russian, not your answer.
