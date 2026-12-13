\# C6 — Check for credentials before commits



\## Context

A teammate could accidentally stage an API key, password, or private

key. If it reaches the shared repository, someone with access could

use it to act with the credential's permissions.



\## Options

1\. Ask teammates to review staged files before every commit.

2\. Run an automatic check on the staged snapshot before Git commits it.



\## Decision and evidence

We chose option 2. The check rejected a staged dummy token and exited

with code 1. Git ran the hook on a clean commit, e5d1ece, and allowed

the commit. The check reports filenames without printing their contents.



\## Trade-offs

Each clone needs to enable the hook. It covers a small set of common

credential patterns and can miss other formats. If the team needs a

check that runs for everyone, we would add a scanner in CI.

