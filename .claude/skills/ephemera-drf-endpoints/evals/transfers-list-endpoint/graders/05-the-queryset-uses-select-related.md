---
type: llm
focus: trace
weight: 1
---

The queryset uses select_related for the file and prefetch_related for recipients, so listing does not cause N+1 queries
