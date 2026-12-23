# Security policy

## Supported versions

Security fixes go into the latest release of Szkarpawa (and the development branch
`develop`). Older releases are not patched.

## Reporting a vulnerability

Please do not report vulnerabilities in public issues or pull requests.

Use GitHub's private vulnerability reporting: open the **Security** tab of
<https://github.com/Daldek/Szkarpawa>, choose **Report a vulnerability** and describe
the problem, the affected version and, if possible, how to reproduce it. You get an
answer as soon as the maintainer can read the report; a fix is released as a patch
version and credited in the CHANGELOG unless you prefer otherwise.

## Scope

Szkarpawa is the framework every Nogat computation tool runs on, so a defect here
reaches every tool. It makes no network request of its own. Reports about the path
policy of the MCP server (`--allow-dir`) and of the dispatcher, the REST server (its
keys and their files, request limits, jobs, the refusal of path options and of other
hosts and sites, its logs), unsafe
parsing of command lines, JSON inputs or settings, or the supply chain of the package
are in scope.
