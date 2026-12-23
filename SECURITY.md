# Security policy

Box Beacon is produced by Demi War Gods Software.

Box Beacon watches the networks of small offices and the MSPs who look after them, so security problems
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

- Every page and API needs a login; agents use their own revocable tokens or
  certificates. What each person may do is checked on the server.
- The one exception is the view-only wall screen for TVs. It is off until
  switched on, has its own port, only answers the local network (never through
  Cloudflare), uses a secret address that can be replaced, and shows names and
  colours only. Other pages can only show it inside themselves if you name
  them in Settings.
- Box Beacon only reads from your devices. It never sends them commands.
- Secrets stay on the Box Beacon machine, readable only by Box Beacon, and are
  only used to sign in to the service they belong to.
