---
type: llm
focus: trace
weight: 1
---

Every test that calls an unrouted view function directly wraps the call in transaction.atomic(), so a refusal can't break the test's own transaction (ATOMIC_REQUESTS is on)
