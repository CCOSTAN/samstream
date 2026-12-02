# Security policy

## Supported versions

Only the latest release gets fixes. Please update before reporting.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use GitHub's private reporting instead:
[Report a vulnerability](https://github.com/Mrslimon/samstream/security/advisories/new).
Only the maintainer can see it.

Include what you found, how to reproduce it, and which version and TV model you used.
Do not include real tokens, certificates, PINs or your Samsung account details; describe
them instead.

You can expect an answer within about a week. This is a hobby project run by one person,
so fixes are best effort, but a confirmed problem is taken seriously and credited in the
changelog if you want.

## What counts

Examples: the integration leaking the stored Samsung certificate or TV tokens, a way to
control a TV without being on its network or without approval, or unsafe handling of URLs
and payloads sent to the TV. Bugs with no security impact belong in a normal
[issue](https://github.com/Mrslimon/samstream/issues/new/choose).
