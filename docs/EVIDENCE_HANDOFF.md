# Evidence handoff between builds

This file defines the release-to-release contract requested for the project.

For every future improved ZIP:

1. Copy the previous `evidence/` directory forward unchanged.
2. Verify every existing SHA-256 from `evidence/index.json`.
3. Add new machine-readable receipts/screenshots/exports under the matching `level_XX_*` directory.
4. Append new entries to the evidence index with timestamp, evidence class and SHA-256.
5. Never mark a level CLOSED without at least one verified artifact.
6. Never replace REAL evidence with synthetic evidence.
7. Record the closure/reopen timestamp in Acceptance Center.
8. If a later bug invalidates old evidence, add a superseding/correction receipt; do not silently delete history.

This makes every release ZIP a self-contained audit snapshot: source code + current acceptance state + the proof used to justify that state.
