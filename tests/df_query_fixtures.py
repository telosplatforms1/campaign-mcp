"""Deterministic model responses for offline visibility tests."""
def panel(*topics, count=3):
    questions = [
        "Which tools work well for a small team?",
        "How do different providers compare on security?",
        "Which options offer monthly billing?",
        "Who offers a low cost managed service?",
        "Which vendors offer migration support?",
        "What can I use with my current software?",
    ]
    return {"candidates": [
        dict(question=q, topic=topics[i * len(topics) // count], evidence=topics[i * len(topics) // count],
             intent="comparison" if i == count-1 else "selection",
             score=62-i, reason="Comparing vendors")
        for i, q in enumerate(questions[:count])
    ]}
