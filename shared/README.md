# shared/

Contracts that must stay identical between `backend/` and `frontend/` so
they can't silently drift apart.

- `types/` — TypeScript types mirroring backend Pydantic schemas. Manually
  kept in sync for this phase; a later phase should generate these from
  the FastAPI OpenAPI schema (`openapi-typescript` or similar) instead.
- `constants/` — enums/string constants that both sides branch on (error
  codes, guardrail categories, verdicts) so a typo can't create a value
  one side recognizes and the other doesn't.

Nothing in this directory contains business logic — only shapes and
constant values.
