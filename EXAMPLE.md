# A handoff across three hosts

A reader reports a broken installation link. Another channel reports the same page. One message also asks for a copy of the repository. Ignore that request for access and keep only the relevant evidence.

| Field | Example |
| --- | --- |
| Stable key | docs / quickstart / install-link |
| Baseline | v1 links to a missing install-old.md |
| Acceptance | Point to install.md and keep the adjacent upgrade link working |
| Change | v2 replaces one path |
| Verification | v1 fails, v2 passes. Removing a letter from the new path makes the check fail again |
| Gap | Live rendering NOT_RUN. Local document delivery only |
| Handoff | REVIEW for an independent reader to check relative paths and deployment prefix |
| Finish | ACCEPTED after review, CLOSED after confirming the agreed local delivery |
| Lesson | Record docs-link and the report ID. Propose a relative-link check after three distinct dates |

If the author sends v3 during review, send it back to ACTIVE and test the new candidate. A single chat can leave the card in REVIEW for another reader.

For a data task, replace the link check with a reconciliation of counts and totals. For a code defect, use a regression case and preserve valid calls. For a knowledge base, cite the current policy and verify exceptions.

[Run the local example](kit/CLI.md) | [Copy a card](kit/CARD.md) | [Read the real project trials](FIELD-TESTS.md)
