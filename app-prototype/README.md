# OMEGAPLUS application shell prototype

Mobile-first, static front-end concept for APP-1. Open `index.html` in a browser; no build step or server is required.

## Included
- Overview dashboard and workspace navigation
- Fixture discovery with search and competition/status filters
- Session-only fixture selection
- Prediction Centre workflow explanation
- Multi-Match research-set builder (no odds/accumulator calculation)
- Guided command navigation

## Safety and scope
All fixture rows are illustrative sample records, not verified real-world fixtures. No predictions, probabilities, odds, model outputs, API calls, authentication, persistence or production endpoints are implemented. The interface labels this explicitly. The forecast workflow remains unavailable until the API contract is approved and an actual provider/model service exists.

## Next integration gates
1. Product and engineering review of navigation, terminology and responsive behaviour.
2. API-1 contract approval.
3. Implement authenticated API client and typed generated contracts.
4. Replace sample fixture adapter with verified provider data.
5. Add forecast job polling and result/abstention views only after provider deployment.
