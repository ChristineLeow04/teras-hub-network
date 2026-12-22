# C6 Security

| Risk | Possible damage | Impact |
|---|---|---|
| A tenant reaches the building IoT network | They could view CCTV footage or reach building devices. | High |
| Someone changes the IoT switch to standalone mode | If the controller is lost, the switch could stop enforcing the IoT traffic rules. | High |
| A teammate commits a password, API key, or private key | Someone with access to the repository could use the credential with its permissions. | High |
| IPv6 traffic is allowed while access rules only cover IPv4 | A tenant could reach a building device over IPv6 even though the same access is blocked over IPv4. | High |
| A C4 API token is exposed in a public repository | Someone who can reach the API could read network plans with a `viewer` token or run an approved change early with a `netops` token. | High |

## Protection

### Credential check

The [pre-commit hook](hooks/pre-commit) blocks staged credentials that match known patterns and reports only filenames. It can miss a token pasted on its own and does not scan earlier commits ([ADR-006](../docs/adr/ADR-006-c6-credential-check.md)).

Enable it in each clone from the repository root.

```bash
git config --local core.hooksPath c6/hooks
```

### IPv6 isolation

The [isolation test](evidence/ipv6-tenant-isolation.txt) checked reply MAC addresses because startup and research share IPv6 addresses. The current intent assigns no IPv6 addresses to building IoT hosts.

### Week 10 incident – leaked API token

In the [Week 10 scenario](../docs/adr/ADR-012-curveball-leaked-api-token.md), a contractor found a token that had been public for three days. We assume someone used it. The original API design had no token expiry, revocation or audit trail.

#### Implemented controls

- The API listens only on loopback inside the lab container. Clients log in with a name and secret. Secrets stay in the Git-ignored `c4/.env` file. The [intent](../c1/intent/teras-hub.yaml) stores the variable names.
- Tokens expire after 900 seconds (15 minutes). The [schema](../c1/yang/teras-hub-intent.yang) limits the lifetime to 60–3600 seconds.
- A `viewer` can run PLAN, VERIFY and DRIFT. A `netops` token also permits APPLY, but only for the commit approved on the host.
- The API records requests in `c4/build/api/audit.log` by time, token ID, role, result and approved commit where applicable. It omits token values.

#### Incident response

1. Add the exposed token ID to `api/revoked-token` in the intent. Commit the change, run CHECK and approve the commit on the host.
2. Review PLAN and run APPLY with a fresh `netops` token. Confirm that the old token returns HTTP 401.
3. Before the next scheduled change, review the token's audit entries and all intent commits since exposure. Confirm that VERIFY passes and DRIFT reports no differences.

If the client secret also leaked, rotate it in `c4/.env` and run `bash c4/api.sh restart`. This manual step leaves existing tokens valid until expiry or revocation.

#### Recorded lab results

In the [replay](../c4/evidence/curveball-leaked-token.txt), both dummy tokens could read the plan. The API denied `viewer` APPLY (403). The approved `netops` APPLY made no changes (200). An unapproved edit blocked APPLY (409).

Both revoked tokens returned 401 and a fresh token worked. CHECK rejected a three-day lifetime and a test secret in the intent. After 900 seconds, both expired tokens still returned 401 when removed from the revocation list. VERIFY passed and DRIFT found no differences.

#### Residual risk and proposed improvement

Someone could use a token before expiry or revocation. The audit log cannot establish who used it. Direct shell and host CLI actions fall outside these API controls.

We propose adding a secret scanner in continuous integration (CI) to catch leaks that the local hook misses.
