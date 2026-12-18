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


## Follow-up review of the three B2B integration leads (18 December 2026)

This review checks public vendor material only. It does not establish contractual entitlement, regulatory approval, or production readiness.

### SBT Capital — strongest locally relevant lead; API scope still unproven

Public material presents SBT Capital as a Nigerian-founded sportsbook technology supplier. Its website includes a clearly labelled **mock sandbox** API explorer with an event/market read example and an illustrative SDK snippet. The page explicitly says SDK names and code are illustrative and that actual availability/endpoints depend on the project. The white-label product page describes bet slips, player account management, cashier, risk controls and a vendor-provided sandbox during onboarding. It also distinguishes a white-label arrangement from a turnkey arrangement where the operator holds its own licence. Its custom-development page says SBT does not itself provide a gambling licence.

**What this establishes:** a plausible Nigeria-focused B2B sportsbook/platform discussion, and public examples of market/event data and a mock sandbox.

**What it does not establish:** a published production API specification, a working external bet-placement API, end-user delegated account access into existing retail bookmakers, sandbox credentials, an OMEGAPLUS integration entitlement, or a licence covering OMEGAPLUS. The public $4,000 starting figure is vendor marketing for a white-label integration, not a quote for the proposed OMEGAPLUS use case.

Official references:
- https://www.sbtcapital.ng/
- https://www.sbtcapital.ng/products/white-label-sportsbook
- https://www.sbtcapital.ng/products/custom-platform-development
- https://www.sbtcapital.ng/markets/nigeria-west-africa

**Status: shortlist for a technical discovery call; not approved.**

### B2B Games — promising modular/API-first operator infrastructure; API evidence incomplete

Its public site describes infrastructure for **licensed operators**, including sportsbook, player-account management, payments, wallet/ledger, bet management and settlement, odds/data feeds, trading/risk integrations and third-party APIs. It explicitly says availability is subject to regulation and provider agreements, and its regulatory notice says products are offered only where permitted and subject to licensing, approvals and operator eligibility.

**What this establishes:** the product category is a closer architectural fit if OMEGAPLUS eventually becomes part of a licensed sportsbook operator stack or integrates with one.

**What it does not establish:** public API reference/specification, endpoint-level wager acceptance contract, a developer sandbox, a Nigerian operator licence or approved local operating arrangement, commercial terms, or support for linking individual users' pre-existing retail bookmaker accounts.

Official reference: https://b2bgames.co/

**Status: shortlist for technical and regulatory due diligence; not approved.**

### Altenar — established operator-platform route; not a retail account connector

Altenar markets managed, turnkey and white-label sportsbook technology for Nigerian operators. Its Nigeria page describes PAM, risk management, data feeds, payments and licensing/compliance assistance. Its broader sportsbook material says the platform can integrate with existing PAM systems, front ends, payment providers and third-party services through APIs.

**What this establishes:** a plausible platform supplier for an operator that wants to run a branded sportsbook or integrate sportsbook capability into its own operator stack.

**What it does not establish:** public endpoint-level bet-placement API documentation, sandbox access, an agreement for OMEGAPLUS to place bets into each user's separate retail bookmaker account, or licensing coverage for an OMEGAPLUS-run consumer betting service.

Official references:
- https://altenar.com/services/business/nigeria/
- https://altenar.com/en-us/services/sportsbook/

**Status: shortlist only if the business model changes toward a licensed sportsbook/operator integration; lower fit for personal-account automation.**

## Important architecture and business-model distinction

These three vendors are **sportsbook platform suppliers**, not verified connectors that let OMEGAPLUS place bets inside a user's existing SportyBet/Bet9ja/BetKing/1xBet account. Their advertised workflows generally imply an operator platform with its own player accounts, wallet, KYC, compliance and settlement arrangements.

Therefore keep two integration tracks separate:

1. **Personal bookmaker account connector:** requires each retail bookmaker to explicitly authorize delegated third-party access and automated wager placement into that user's own account. None of the three B2B leads has demonstrated this capability publicly.
2. **Licensed sportsbook/operator integration:** OMEGAPLUS (or a separate licensed operating entity/partner) integrates with a B2B supplier's sportsbook, player accounts and settlement stack. This is a different commercial and regulatory undertaking; do not assume the software supplier's licence or contracts automatically authorize OMEGAPLUS.

## Updated recommendation

1. Contact **SBT Capital** first for a Nigeria-specific technical discovery, because it is locally focused and publicly exposes a mock API explorer and onboarding sandbox claims.
2. Contact **B2B Games** in parallel for a modular API-first architecture proposal and written confirmation of Nigerian market/operator eligibility.
3. Keep **Altenar** as a comparison vendor if OMEGAPLUS evaluates a full licensed-operator platform route.
4. Do not select a vendor, pay setup fees, collect user bookmaker credentials, or enable live betting based on marketing pages. Obtain written answers to the mandatory due-diligence questions above, plus a real sandbox, API specification and a legal review of the proposed operating model.

No vendor has been contacted or endorsed by OMEGAPLUS. No account, API key, sandbox credential or live wagering connection has been created.
