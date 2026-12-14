# Local queue reference

Run commands from the target project root with Python 3.9+ and sqlite3. The queue CLI stays local. The separate loop.py runner can use external tools when configured.

```sh
python3 .maintainer/run.py doctor
python3 .maintainer/run.py demo
python3 .maintainer/run.py prompt intake
python3 .maintainer/run.py prompt work
python3 .maintainer/run.py prompt review
python3 .maintainer/run.py prompt retro
```

Doctor checks prompt assembly and counts unknowns. Demo uses a temporary database. The example below writes real local records with fictional roles. In a project each owner performs their own step using actual evidence.

```sh
python3 .maintainer/run.py add docs-17 'Broken installation link'
python3 .maintainer/run.py move docs-17 1 READY lead 'Document edit authorized. Check path existence.'
python3 .maintainer/run.py move docs-17 2 ACTIVE editor 'Claimed against v1'
python3 .maintainer/run.py move docs-17 3 REVIEW editor 'Card 17 shows failing and passing links' --candidate v2
python3 .maintainer/run.py move docs-17 4 ACCEPTED peer 'Checked v2 link and adjacent paths' --candidate v2
python3 .maintainer/run.py move docs-17 5 CLOSED lead 'Local handoff confirmed' --candidate v2
python3 .maintainer/run.py show docs-17
python3 .maintainer/run.py list
python3 .maintainer/run.py lesson docs-link 2026-01-01 docs-17
```

- **Concurrency.** The same key and summary can be added twice safely. Reconcile a different summary manually. Each move must supply the current revision. Refresh on conflict. Only the current owner can submit or block active work. A returned review retains the owner and clears the candidate.
- **Storage.** Use .maintainer/local/queue.sqlite on one machine. Store references to approved evidence. Separate clones have separate queues. Use a transactional shared service across machines. Never synchronize live SQLite files.
- **Authority.** Actors and versions are text. The host authenticates identities, verifies evidence and enforces permissions. A queue state never authorizes external operations.
- **Lessons.** Repeated evidence on the same date counts once. Three different dates produce a proposal. A rule still requires approval. Manual dates follow the project calendar. Automatic records use UTC.

For repeated scans, check execution and exact candidate approval see [the runtime guide](RUNTIME.md).
