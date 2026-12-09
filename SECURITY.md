# Security policy

## Report a vulnerability

Open the repository's security advisories page and select **Report a vulnerability** if private reporting is available. If the button is unavailable, open a GitHub issue asking for a private reporting channel and leave the vulnerability details out of the public issue. [BugNova security advisories](https://github.com/zarishnasir123/bugnova/security/advisories) ? [GitHub private reporting guide](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)

In the private report, include the affected commit, the relevant component or endpoint, the expected and observed behavior, and the impact. Use a local instance with synthetic accounts for any reproduction. Redact credentials, tokens, and personal data from screenshots and logs.

## Application configuration

Keep local environment files, signing keys, and database credentials outside Git. The repository's `.env.example` files show the settings needed for a local setup. For production environment variables, HTTPS, trusted proxies, request limits, and logging, refer to the backend guide. [Backend hardening](backend/docs/hardening.md)
