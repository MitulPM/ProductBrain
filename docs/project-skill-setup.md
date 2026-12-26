# Set up the Codex project skill

In Settings → Agent access, choose **Set up Codex project skill**. Select
the exact project folder you own, review the four fixed relative file changes
(the skill, two references, and version receipt), and choose **Install project
skill**. A legacy `productbrain-graph` skill is detected separately and is not
read, replaced, or assigned new triggers. Unrelated project folders and host
settings remain unchanged.

The installed version receipt records the project, host and exact SHA-256 for
each bundled skill file. The version-one local receipt contains the selected
absolute project location for compatibility; keep that receipt private and do
not publish it with your repository. The desktop does not connect a Codex account, start
a model, configure MCP, issue an agent data grant, or send private context.
The host can discover the project-local skill on its next normal start. This
is setup, not proof that a model will choose a particular tool or trigger.

To remove an unchanged installation, select that project again or inspect the
already selected project. Review the exact removal diff and choose **Remove
unchanged project skill**. An edited receipt, extra file, changed directory
identity, linked path or existing unowned target is refused; no shared parent
or legacy skill is pruned. A failed or uncertain confirmation should be
inspected again before retrying. Current native setup is Codex/Linux only;
Claude Code ordinary setup and live model behavior require separate
qualification.
