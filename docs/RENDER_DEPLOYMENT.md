# Render deployment — OMEGAPLUS Hybrid Engine

This blueprint defines a **new, separate** Render web service named `omegaplus-hybrid-engine`. It does not reference or modify the legacy `Omegaplus-Auto-Prediction-AI` service.

## What the blueprint provisions

- Python web service in Frankfurt.
- Build: `pip install .`
- Start: `omegaplus-serve`
- Health check: `/api/v1/health`
- One 1 GB persistent disk mounted at `/var/data`.
- SQLite performance ledger at `/var/data/omegaplus-performance.sqlite`.
- HTTP Basic authentication credentials supplied manually as Render secrets.
- Automatic deploys disabled until the first manual deployment is reviewed.

The service binds to Render's public port using the platform-provided `PORT` value. The application refuses remote binding without both authentication credentials. Render terminates TLS for public HTTPS requests; use the HTTPS service URL.

## Deployment steps

1. In Render, choose **New → Blueprint** and connect the private repository `ukaeke-stack/omegaplus-hybrid-multimarket-engine`.
2. Select branch `feature/model-12-provider-neutral-capture-orchestration` (or the branch containing this blueprint after it is merged).
3. Review the proposed resource list carefully. Confirm that the new service name is `omegaplus-hybrid-engine`; do not select or attach the old OMEGAPLUS service.
4. Render will prompt for `OMEGAPLUS_ACCESS_USER` and `OMEGAPLUS_ACCESS_PASSWORD`. Set a unique username and a long, randomly generated password in the dashboard. Never commit either value.
5. Review the compute plan and persistent-disk charges shown by Render. The service plan and persistent disk are paid resources. **Do not deploy until the account owner has reviewed and accepted the displayed recurring costs.**
6. Deploy the Blueprint only after confirming the new service and costs.
7. After deployment, verify `https://<new-service>.onrender.com/api/v1/health` returns healthy, then open the root URL and confirm the authenticated research console loads.
8. Verify the database path is under `/var/data` and that a restart preserves the ledger. Do not generate or publish forecasts until real, rights-reviewed input datasets are supplied.

## Operational limits

- This deploys the research console and read-only API, not a live data provider.
- No provider endpoint, API key, historical dataset, fixtures, or result feed is included.
- No sample or demo prediction records are seeded.
- The first deployment will correctly show an empty report ledger.
- Forecast generation remains operator-run and research-only. Model calibration, strict walk-forward validation, automated result polling, and production authorization are not supplied by this Blueprint.
- The 1 GB disk is a deliberately small starting allocation. Render permits increasing disk size but not reducing it; monitor usage before expansion.
- A persistent disk is attached to one instance and prevents multi-instance scaling. It also causes brief downtime during deploys.

## Rollback and safety

Keep the legacy service untouched. If this new service fails its health check, inspect its deploy logs and environment variables; do not repoint the old service or copy its database. Disable or delete only the new service if the owner chooses not to continue, taking care to export any real ledger data first.
