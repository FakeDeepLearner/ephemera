---
type: llm
focus: trace
weight: 1
---

Every test that expects an IntegrityError wraps the failing statement in transaction.atomic() inside pytest.raises
