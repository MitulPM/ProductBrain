# ProductBrain skill preview

The Linux development installer can add a project-local skill for exact ProductBrain evidence reads. It does not connect the host, issue a grant, edit the host's settings, or enable broader tools. Use a disposable project to try this candidate.

1. Run `productbrain skill preview codex /absolute/project` and review the file diff and any detected legacy skill.
2. Run `productbrain skill install codex /absolute/project CONFIRMATION` using the confirmation from that preview.
3. With a separately configured and authorized ProductBrain server, select `productbrain` and supply the exact evidence reference. If no such connection is available, the skill reports that it did not read ProductBrain data.

For the Claude Code directory layout, use `claude-code` instead of `codex`. Path support is not full host qualification. The same skill source is used in both layouts. Legacy `productbrain-graph` remains untouched.

Run `productbrain skill uninstall codex /absolute/project` to remove a matching installation. If the skill was edited, uninstall stops without removing it. Copy or review those changes before removing the directory manually. Unrelated project settings are never rewritten.
