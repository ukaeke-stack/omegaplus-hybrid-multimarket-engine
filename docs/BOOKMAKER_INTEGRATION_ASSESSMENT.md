# Bookmaker integration assessment — Nigeria

**Assessment date:** 2026-12-18  
**Decision:** Do not connect a live bookmaker account or implement browser automation. No reviewed retail bookmaker currently meets the evidence threshold for an approved automated-wager adapter.

## Executive decision

OMEGAPLUS should keep the bookmaker adapter boundary provider-neutral and keep live execution disabled. We can proceed with sandbox/paper-trading interfaces and a formal vendor due-diligence process. A retail bookmaker becomes eligible only after it supplies written authorization for the exact automated account access and wager-placement use case, documented API specifications, a test environment, commercial terms, and jurisdictional confirmation.

A public odds feed, affiliate feed, booking-code converter, account-funding API, or a third-party site that can generate/load a bet slip is **not** proof of authorized automated wager placement.

## Retail bookmaker findings

| Candidate | Evidence reviewed | Automated wager integration verdict |
|---|---|---|
| SportyBet Nigeria | Its published Nigeria terms require customers to keep account credentials confidential; reserve rights to block automated/robotic traffic; prohibit robots or similar devices from interfering with the website/software; and reserve broad account restrictions. The terms do not document a public third-party bet-placement API. | **Do not automate the consumer website or use undocumented endpoints.** Seek written approval and a documented partner API before considering an adapter. |
| Bet9ja | Its current published general terms expressly prohibit automated systems, bots, scripts or software to automate betting activity, and prohibit automated extraction of its information/data. | **Not eligible under the reviewed terms** unless Bet9ja provides a written, contractually valid exception and supported API. |
| BetKing | Public third-party technical material describes odds access/booking-code workflows, but this is not authoritative evidence of a supported bet-placement API or permission to automate a customer's account. | **Unverified; not approved.** Obtain official documentation and written authorization directly from BetKing. |
| 1xBet Nigeria | Its official customer information describes manual bet-slip placement and one-click betting. This is not a developer API. Secondary technical research reports no public developer API, but that claim must be confirmed directly with the operator. | **Unverified; not approved.** Do not reverse-engineer private endpoints or automate the consumer UI. |

## B2B platform route to investigate

A different route is to contract with a licensed sportsbook operator or an authorized B2B sportsbook platform that explicitly supports a documented API for bet acceptance and settlement. This may be more realistic than automating individual consumer accounts, but it changes the commercial and regulatory model: OMEGAPLUS may be treated as an operator, technology supplier, agent, or other regulated participant depending on the actual arrangement and jurisdiction.

Potential discovery leads (not endorsements, approvals, or confirmed counterparties):

- **SBT Capital** publicly markets Nigerian/African white-label and turnkey sportsbook technology. Its public material describes an operator platform, not a verified API for placing bets into personal retail bookmaker accounts.
- **B2B Games** publicly describes API-first sportsbook, player-account, wallet and settlement infrastructure for licensed operators.
- **Altenar** publicly markets sportsbook software for operators in Nigeria, including managed and white-label solutions.

These are vendor leads only. No relationship, API entitlement, licence status for OMEGAPLUS, pricing, or technical compatibility has been verified.

## Mandatory vendor due-diligence questions

Do not approve a provider until all items are answered in writing and independently reviewed:

1. Are you the bookmaker/operator, its formally authorized technology provider, or an intermediary? Identify the contracting legal entity and the operator holding the relevant licence.
2. Do your terms and contract expressly permit OMEGAPLUS to submit wagers automatically on behalf of individually authenticated end users?
3. Is there a documented, supported API for account linking, market/odds lookup, bet quotation, bet placement, acceptance/rejection, bet status, settlement, and reconciliation?
4. Is delegated authorization/OAuth or an equivalent scoped credential flow supported? Confirm that user passwords, OTPs, session cookies and device tokens are not required to be collected by OMEGAPLUS.
5. Is there a sandbox with realistic rejection, timeout, duplicate, partial-acceptance, price-change and settlement cases?
6. What idempotency key, transaction reference, request-signing, rate-limit, retry and dispute mechanisms are supported?
7. Which Nigerian states/jurisdictions are supported, what licence covers the activity, and what KYC, age, responsible-gambling, AML, privacy and recordkeeping obligations apply to OMEGAPLUS?
8. What are the commercial terms, production support SLA, security certifications/audit reports, data-processing terms, incident notification obligations and termination/export provisions?
9. Can each end user retain their own bookmaker account and independently revoke OMEGAPLUS authorization?
10. Does the operator explicitly approve the proposed risk controls, stake ceilings, per-user opt-in, audit logging, emergency stops and automated execution rate?

## Integration acceptance gates

A provider adapter remains disabled until:

- legal/compliance review confirms the precise OMEGAPLUS role and jurisdictional permission;
- the operator/provider gives written permission for automated wager placement, not merely odds access or affiliate activity;
- API documentation, sandbox credentials and commercial agreement are verified;
- delegated account linking and revocation are tested without collecting reusable user passwords;
- contract tests cover odds changes, rejected bets, timeouts, duplicate submissions, partial acceptance, voids, settlement corrections and reconciliation;
- user opt-in defaults OFF; platform and user risk ceilings, independent authorization, duplicate prevention, global/user kill switches and immutable audit are enforced;
- paper-trading and controlled production-readiness tests pass independently.

## Architecture decision for the current OMEGAPLUS project

- Keep the provider adapter interface neutral; do not hard-code SportyBet, Bet9ja, BetKing or 1xBet assumptions into the core.
- Separate market/odds ingestion from wager execution. A provider may be approved for data only and still be denied for account access or bet placement.
- Model capabilities separately: `odds_read`, `account_link`, `bet_quote`, `bet_place`, `bet_status`, `settlement_read`.
- Require explicit provider, jurisdiction and capability allowlists. Empty allowlists fail closed.
- Store credentials only in a managed secrets vault using delegated, revocable credentials; never in source control, user preference tables, logs or ordinary application configuration.
- Keep `live_execution_enabled=false` until every acceptance gate passes. Paper trading must not call a real-money endpoint.
- Do not use browser automation, private/mobile-app endpoints, scraping, booking-code conversion or credential sharing as substitutes for an authorized API.

## Sources reviewed

- SportyBet Nigeria, official Terms and Conditions: https://www.sportybet.com/ng/help?nav=terms-and-conditions
- Bet9ja, official General Terms and Conditions (Version 9, effective 9 April 2026): https://help.bet9ja.com/help/general-terms-and-conditions
- 1xBet Nigeria, official how-to-bet information: https://1xbet.ng/en/information/howbet
- SBT Capital, Nigeria/West Africa sportsbook technology: https://www.sbtcapital.ng/markets/nigeria-west-africa
- B2B Games, African gaming infrastructure: https://b2bgames.co/
- Altenar, sportsbook solutions for Nigeria: https://altenar.com/services/business/nigeria/

Third-party API articles were used only as discovery signals, not as proof of bookmaker authorization. Vendor marketing claims are not treated as verified capabilities. This assessment is a technical screening, not legal advice or a final regulatory opinion.
