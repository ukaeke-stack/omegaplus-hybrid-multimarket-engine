# Phase 5 WP42 — Scheduler runtime bootstrap and lifecycle

## Implemented

- Add a controlled runtime wrapper that runs deployment preflight before starting the scheduler loop.
- Require the scheduler runner to have a cycle lock and the exact health store owned by the runtime.
- Verify that preflight lock/health database paths match the configured lock and health store.
- Return a combined report containing storage readiness and scheduler service-loop results.
- Release the cycle lock and close the health store in a `finally` block, including when preflight or service execution raises.

## Composition contract

Deployment code must first provision a private persistent storage root, then construct:
1. Trusted server-side active-account directory adapter.
2. Tenant schedule and job queue routers rooted in the same approved storage boundary.
3. Scheduler cycle lock and health store using the exact preflight database paths.
4. Tenant scheduler runner with those lock/health instances.
5. Scheduler service loop and runtime wrapper.

The runtime refuses to start without the lock or when the preflight and configured database paths differ.

## Boundaries

This is a lifecycle composition wrapper, not a process supervisor, CLI entry point, HTTP health endpoint, or deployment. It does not provision storage or verify backups, restore, encryption, filesystem locality, multi-host locking, provider credentials or real identity-provider integration. The caller must own the runtime resources and must not reuse the closed health store after `run()` returns.
