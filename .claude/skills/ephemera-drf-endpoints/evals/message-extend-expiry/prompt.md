---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Users want to be able to extend how long a message stays available. Add an endpoint where the owner of an email message can set a new expires_at. It has to be in the future and at most 7 days from now. Don't allow it on revoked messages.
