"""Optional command-line client for a user's loopback chat-completions server."""

from datetime import datetime, timezone

import httpx

from .visibility import answer_visibility_report, record_answer_samples


def probe(website, model, port, limit, days):
    """Ask due questions locally. Keep failures out of the visibility denominator."""
    if not model or not model.strip() or len(model) > 80:
        raise ValueError("Set --model to the name of a locally installed model.")
    if not 1 <= port <= 65535 or not 1 <= limit <= 60:
        raise ValueError("Use a valid local port and a limit of 1–60.")
    report = answer_visibility_report(website, days=days, origin="local")
    due = [p["question"] for p in report["questions"] if model.strip().casefold() not in p["engines"]]
    completed = []
    failures = []
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                      follow_redirects=False, timeout=120) as client:
        for question in due[:limit]:
            try:
                response = client.post("/v1/chat/completions", json={
                    "model": model.strip(), "messages": [{"role": "user", "content": question}],
                    "temperature": 0, "max_tokens": 512, "stream": False,
                })
                response.raise_for_status()
                choice = response.json()["choices"][0]
                answer = choice["message"]["content"]
                if (choice.get("finish_reason") not in (None, "stop") or not isinstance(answer, str)
                        or not answer.strip() or len(answer) > 50000 or choice["message"].get("refusal")):
                    raise ValueError("Incomplete answer")
                completed.append(dict(question=question, answer=answer, origin="local",
                                      engine=model.strip(), observed_at=datetime.now(timezone.utc)))
            except httpx.ConnectError:
                failures.append({"question": question, "error": "Local server unavailable"})
                break
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                failures.append({"question": question, "error": type(error).__name__})
    if completed:
        record_answer_samples(website, completed)
    return {"origin": "local", "model": model, "due": len(due), "completed": len(completed),
            "failures": failures, "remaining": len(due) - len(completed)}
