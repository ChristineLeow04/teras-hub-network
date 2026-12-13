# C6 Security

| Risk | Possible damage | Impact |
|---|---|---|
| A tenant reaches the building IoT network | They could view CCTV footage or reach building devices. | High |
| Someone changes the IoT switch to standalone mode | If the controller is lost, the switch could stop enforcing the IoT traffic rules. | High |
| A teammate commits a password, API key, or private key | Someone with access to the repository could use the credential with its permissions. | High |
| IPv6 traffic is allowed while access rules only cover IPv4 | A tenant could reach a building device over IPv6 even though the same access is blocked over IPv4. | High |

## Protection

The pre-commit hook scans the files staged for a commit for common credential patterns. If it finds a match, it shows the filename and blocks the commit.

To enable the hook, run this from the repository root:

```bash
git config --local core.hooksPath c6/hooks