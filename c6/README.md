\# C6 Security



| Risk | Possible damage | Impact |

|---|---|---|

| A tenant reaches the building IoT network | They could view CCTV footage or reach building devices. | High |

| Someone changes the IoT switch to standalone mode | If the controller is lost, the switch could stop enforcing the IoT traffic rules. | High |

| A teammate commits a password, API key, or private key | Someone with access to the repository could use the credential with its permissions. | High |



\## Protection



The pre-commit hook scans the staged files for common credential

patterns. It reports matching filenames and stops the commit.



Enable it from the repository root with

`git config --local core.hooksPath c6/hooks`. If the clone already uses

a custom hook path, integrate this check into the existing setup.



\## Test results



\- A staged dummy API token was blocked with exit code 1.

\- A clean commit (`e5d1ece`) ran the hook automatically and succeeded.



The hook checks selected patterns. Each clone must enable it locally.



Decision record: \[ADR-006](../docs/adr/ADR-006-c6-credential-check.md).

