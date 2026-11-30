---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Start building out the transfers API. First endpoint: a GET that lists the logged-in user's file transfers, newest first, paginated like the email message list. Each transfer should include its file info (name and size) and its recipients.
