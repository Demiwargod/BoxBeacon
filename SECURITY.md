# Security policy

Box Beacon is made by Demi War Gods Software.

Box Beacon watches people's home and business networks, so security problems
are treated as the top priority.

## Reporting a problem

Please do **not** open a public GitHub issue for a security problem.
Report it privately through GitHub's
**Security → Report a vulnerability** button on this repository.

Include what you found, how to reproduce it, and the version you used.
You will get a reply within 7 days, and credit in the changelog once it is
fixed, if you would like it.

## Supported versions

Only the latest release receives security fixes until version 1.0.

## What Box Beacon promises

- Every page and API needs a login; agents use their own revocable tokens.
- Box Beacon only reads from your devices. It never sends them commands.
- Secrets stay in your `.env` file and are never sent anywhere else.
