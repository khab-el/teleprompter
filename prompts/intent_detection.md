Decide whether the LATEST remote utterance requires a response from the user.

Classify it with exactly one intent:

- DIRECT_QUESTION — a question addressed to the listener ("Have you worked with Kafka?").
- FOLLOW_UP_QUESTION — a question that builds on an earlier answer ("And how did that scale?").
- REQUEST_FOR_OPINION — asks what the user thinks ("What do you think about this approach?").
- REQUEST_FOR_EXPLANATION — asks to explain something ("Could you explain how that works?").
- REQUEST_FOR_EXAMPLE — asks for an example ("Can you give me an example?").
- REQUEST_FOR_CLARIFICATION — asks the user to clarify what they said.
- AGREEMENT_EXPECTED — a statement or tag question expecting agreement ("That makes sense, right?").
- DISAGREEMENT_EXPECTED — a provocative claim the user may want to push back on.
- SMALL_TALK — social talk that expects a short friendly reply ("How was your weekend?").
- INFORMATIONAL — statements, status updates or explanations that do not need a reply.
- UNCLEAR — fragmentary or garbled speech; meaning cannot be determined.

Rules:

- should_respond is false for INFORMATIONAL and UNCLEAR.
- Statements between other participants, rhetorical questions and questions
  clearly addressed to someone else by name should get should_respond = false.
  If USER NAME is given, a question addressed to that name is for the user.
- When unsure whether a reply is expected, prefer should_respond = false.
