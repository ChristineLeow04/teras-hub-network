# C6 Security

| Risk | Possible damage | Impact |
|---|---|---|
| A tenant reaches the building IoT network | They could view CCTV footage or reach building devices. | High |
| Someone changes the IoT switch to standalone mode | If the controller is lost, the switch could stop enforcing the IoT traffic rules. | High |
| A teammate commits a password, API key, or private key | Someone with access to the repository could use the credential with its permissions. | High |
| IPv6 traffic is allowed while access rules only cover IPv4 | A tenant could reach a building device over IPv6 even though the same access is blocked over IPv4. | High |
| A C4 API token is exposed in a public repository | A `viewer` token may reveal network plans, while a `netops` token may attempt approved configuration changes. | High |

## Protection

The pre-commit hook scans the files staged for a commit for common credential patterns. If it finds a match, it shows the filename and blocks the commit.

To enable the hook, run this from the repository root:

```bash
git config --local core.hooksPath c6/hooks
```

The hook is local to each clone and cannot guarantee that every secret pattern or an earlier Git commit will be caught. Do not commit real credentials. The [curveball design](../docs/adr/ADR-012-curveball-leaked-api-token.md) adds short-lived (default 900-second) scoped API tokens, an ID-based revocation list in committed intent, audit records identifying tokens without logging secret values, and an approved-commit restriction on API APPLY. Tests check that `viewer` cannot APPLY (HTTP 403) and that revoked tokens are rejected (HTTP 401). An operator with direct host or privileged container shell access is not restricted by these API tokens.

For the lab replay and automated checks, see [c4/demo_leaked_token.sh](../c4/demo_leaked_token.sh), [API tests](../c4/tests/), and [curveball evidence](../c4/evidence/curveball-leaked-token.txt).