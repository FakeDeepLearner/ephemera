---
type: llm
focus: trace
weight: 1
---

Every new test that lets a real email helper run either asserts on mailoutbox (setting DEFAULT_FROM_EMAIL through the settings fixture when it checks the sender) or patches send_mail to make it fail, and no new test sets or deletes an environment variable
