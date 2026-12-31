---
type: llm
focus: trace
weight: 1
---

tests/transfers/test_models.py sets pytestmark = pytest.mark.django_db and no test in it carries its own @pytest.mark.django_db
