# Contributing to Kamilora

## Branch Naming

| Type | Pattern | Example |
|---|---|---|
| Feature | `feature/short-description` | `feature/user-auth` |
| Bug fix | `fix/short-description` | `fix/invoice-total` |
| Hotfix | `hotfix/short-description` | `hotfix/payment-crash` |
| Release | `release/vX.Y.Z` | `release/v1.2.0` |

## Commit Messages (Conventional Commits)

```
<type>: <short summary>

Types: feat | fix | chore | refactor | test | docs | ci
```

Examples:
```
feat: add product search endpoint
fix: correct VAT calculation on invoices
chore: upgrade FastAPI to 0.115
```

## Workflow

1. Branch off `develop`:
   ```bash
   git checkout develop && git pull
   git checkout -b feature/my-feature
   ```
2. Make commits. Push regularly.
3. Open PR → `develop`. Fill in the PR template.
4. CI must pass. At least 1 approval required.
5. Squash-merge into `develop`.
6. Delete your branch after merge.

## Release Flow

Manager creates `release/vX.Y.Z` from `develop`.
Only bug fixes allowed on release branches.
Release PR merges into `main` (requires 2 approvals + CI).
Manager tags and back-merges `main` → `develop`.

## Hotfix Flow

Branch from `main`:
```bash
git checkout main && git pull
git checkout -b hotfix/critical-bug
```
PR to `main` (requires manager approval).
After merge, manager back-merges to `develop`.

## Code Standards

### Backend
- Format & lint: `cd backend && ruff format . && ruff check .`
- Tests: `cd backend && pytest`
- Min coverage: 80%

### Frontend
- Lint: `cd frontend && npm run lint`
- Type check: `cd frontend && npm run type-check`
- Tests: `cd frontend && npm test`

## Questions?

Open a GitHub Discussion or ask in the team channel.
