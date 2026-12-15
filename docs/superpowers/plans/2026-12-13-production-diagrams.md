# Production Diagrams Implementation Plan

> **For agentic workers:** Use inline execution for this authorized documentation deliverable; no changes to production systems are required.

**Goal:** Produce an editable multi-page draw.io production architecture for security reviewers and implementers, with explicit unresolved decisions.

**Architecture:** Native, uncompressed draw.io XML and SVG previews share a small standard-library scene generator. Six pages cover context, network policy, target integration, access lifecycle, recovery and the decision register.

**Tech Stack:** Python standard library, mxGraph XML, SVG; installed librsvg/ImageMagick for preview rendering.

**Spec:** `docs/production/README.md`, its four network documents and database recovery document; `docs/decisions/README.md` and linked records.

## Global Constraints

- Accepted design is not evidence of implementation or validation.
- Preserve all pre-existing workspace changes.
- Mark open implementation work and deferred decisions explicitly; do not choose products, listeners, account strategy or network mechanisms on the user's behalf.
- Keep target session traffic regional and authoritative state in DFW.

## Review Focus

- A disconnected region must not appear to admit new sessions autonomously.
- Diagram arrows must distinguish device-initiated AAA from gateway sessions.
- S3 upload must not imply that active recordings already meet the five-second bound.
- OS account strategy and production Kubernetes target integration must stay visibly unresolved.
- Recovery targets and safe promotion must not be represented as tested guarantees.

## Deliverable

- [x] Create `docs/production/diagrams/generate_drawio.py` and six-page `latch-production.drawio`.
- [x] Create matching SVG previews, full-resolution PNGs, a contact sheet and a brief usage/source README.
- [x] Validate native XML references, page bounds, estimated text fit, source links and decision coverage.
- [x] Render and visually review every page; correct material defects.

Verification: six pages, 122 content shapes, 29 connectors, all 27 decision IDs;
no missing source links, invalid references, content-card overlaps or connectors
crossing unrelated cards. Fixed heading crossings found during visual review.
Native diagrams.net import/rendering remains untested; companion SVG/PNG renders
share the generated scene and are not application exports. No existing user
files were modified, staged or committed for this deliverable.

The user explicitly authorized generating the file; execute these reversible documentation steps without another approval gate. No commits or deployment are part of this request.
