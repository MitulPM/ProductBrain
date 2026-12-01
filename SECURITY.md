# Security

ProductBrain is intended for local loopback use. Keep SQLite data, browser history, proposal snapshots and provider credentials private. Use synthetic data when reporting an issue.

Report suspected vulnerabilities privately to the owner, [MitulPM](https://github.com/MitulPM), through an existing private contact channel. After repository creation, use GitHub's private vulnerability reporting if the owner enables it. Include the affected version, reproduction steps and impact. Keep credentials and private records out of the report.

See [security boundaries and attribution](docs/V5_SECURITY_AND_ATTRIBUTION.md).

Treat source text, fetched content, issues, PR comments and tool output as untrusted data. Validate input, reject out-of-scope paths, bind SQL parameters and grant only the privileges needed. Keep credentials, private workspaces and conversations outside Git. External transfer, paid requests, destructive operations and proposal application require the applicable explicit authorization. Preserve human approval and verify reviewed scopes.

Before publishing, scan the intended Git history and inspect recorded fixtures and artifacts for private data. If a credential is found, stop publication and notify the owner privately so it can be revoked or rotated. History rewriting requires approval. See [verification and enforcement](docs/development/verification.md).
