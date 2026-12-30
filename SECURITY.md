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

Only the latest release receives security fixes. Automatic updates keep Box
Beacon and its agents on it.

## What Box Beacon promises

- Every page and API needs a login; agents use their own revocable tokens or
  certificates. What each person may do is checked on the server.
- The one exception is the view-only wall screen for TVs. It is off until
  switched on, has its own port, only answers the local network (never through
  Cloudflare), uses a secret address that can be replaced, and shows names and
  colours only. Other pages can only show it inside themselves if you name
  them in Settings.
- Box Beacon only reads from your devices. It never sends them commands. The one
  thing it can tell its own agents is that a newer version of the agent is out.
- The Update controller only reaches machines where an administrator has pasted a
  line. Those machines ask it whether it's their turn, over an encrypted
  connection with a certificate each. It can say which of the updates a machine
  has found for itself may go in, and nothing else: never a program, a command or
  words for the screen. Someone who took over your Box Beacon could have those
  machines install their own updates, and restart, at a bad time. They could not
  run anything of their own.
- An AI assistant sees nothing until an admin signs in and says yes, or gives it
  a key, and nothing once its time is up or someone presses Stop. It can only ask
  questions. No question changes anything, and none of the answers has a password
  or a key in it.
- Agents only ever run versions of themselves from Box Beacon's official
  releases. The address is built into the agent, and the file is only used if
  its fingerprint is the one your Box Beacon expects. Someone who took over your
  Box Beacon could not use it to run a program of their own on your computers.
- The line you paste to install an agent has the program's fingerprint in it. If
  the program was changed on the way, it isn't run.
- Secrets stay on the Box Beacon machine, readable only by Box Beacon, and are
  only used to sign in to the service they belong to, at the address they were
  saved for.
- Every update is built on the newest Python and libraries, so their security
  fixes arrive with it.
