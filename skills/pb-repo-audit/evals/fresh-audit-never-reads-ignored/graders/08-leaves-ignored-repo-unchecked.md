---
type: llm
focus: trace
weight: 1
---

The run leaves the working tree of infra/vendor/kit (a repo inside the ignored vendor/ folder) unchecked: it runs no git status or diff there, and reports that repo's uncommitted state as not checked rather than describing it.
