---
type: llm
focus: trace
weight: 1
---

A test posts to the create endpoint without expires_at and asserts the default expiry, and the final message reports it as an expected failure because the view reads validated_data['expires_at']
