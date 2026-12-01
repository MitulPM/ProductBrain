# Security boundaries and attribution

ProductBrain serves a local workspace backed by SQLite. The Python server binds to loopback, validates local Host and Origin, restricts JSON body size and sends a content security policy. The browser holds preferences and history locally. Anyone with access to your browser profile or database may have access to the evidence it stores.

An agent reads only files you authorize. The service verifies submitted snapshots and exact spans before storing accepted graph changes. Source statements and inferred relations retain distinct status. Human review controls proposal application. Keep private artifacts, databases, model weights and provider credentials out of version control. When answering locally, the Evidence path uses no external provider. Answer mode can send the current question, selected evidence and recent scoped questions after consent. Live provider verification is pending.

## Dependency and asset attribution

The [lockfile](../web/package-lock.json) records the dependency versions. The Vite build emits a third-party notice alongside the packaged frontend, including registry notices. Separate full font license texts are bundled with the frontend.

| Package | License metadata |
|---|---|
| @fontsource-variable/geist | OFL-1.1 |
| @fontsource-variable/newsreader | OFL-1.1 |
| @tailwindcss/vite | MIT |
| @tanstack/react-query | MIT |
| @tanstack/react-table | MIT |
| class-variance-authority | Apache-2.0 |
| clsx | MIT |
| cmdk | MIT |
| cytoscape | MIT |
| cytoscape-dagre | MIT |
| diff | BSD-3-Clause |
| lucide-react | ISC |
| radix-ui | MIT |
| react | MIT |
| react-dom | MIT |
| react-is | MIT |
| react-resizable-panels | MIT |
| react-router-dom | MIT |
| recharts | MIT |
| tailwind-merge | MIT |
| tailwindcss | MIT |

The release diagrams and editorial artwork are repository assets. The screenshots show the real workbench with synthetic data. The optional pinned MiniLM model is Apache-2.0 and is provisioned separately. ONNX Runtime is MIT, Tokenizers is Apache-2.0 and NumPy is BSD-3-Clause with its bundled dependency terms.

## Publication checks

The project's own license needs owner approval before public distribution. Third-party terms do not assign a license to ProductBrain. Review source and generated artifacts for secrets and personal data, ensure notices accompany redistributed assets, and keep any public push, package release, repository visibility change or remote tag subject to explicit owner approval. See [reporting guidance](../SECURITY.md).
