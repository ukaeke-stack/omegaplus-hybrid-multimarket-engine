# MODEL-48 — Backup artifact content-integrity evidence

## Purpose

Adds a small immutable receipt for the exact bytes of a recovery artifact.
The receipt records an operator-supplied artifact identifier, SHA-256 digest,
byte length, and media type. Verification recomputes the digest and length
against bytes supplied by the caller.

## Contract

- Evidence creation accepts bytes only and records their SHA-256 digest.
- Verification accepts bytes and a validated evidence object only.
- Any content or length change fails verification.
- Artifact identifiers and media types are descriptive metadata, not proof
  of origin, storage location, creation time, or retention policy.

## Operational boundary

This module does not read or write files, access object storage, create database
backups, encrypt artifacts, sign receipts, or restore databases. A digest proves
only that supplied bytes match a previously recorded digest; if an attacker can
replace both the artifact and its receipt, the digest alone does not establish
authenticity. Retain receipts independently and protect them with the signed
checkpoint controls from MODEL-42 onward.

Passing this check is not proof that a database backup is structurally valid,
complete, transactionally consistent, or restorable. Those properties require
isolated restore drills using the actual backup tooling and production-compatible
database versions. No production data is accessed or modified.
