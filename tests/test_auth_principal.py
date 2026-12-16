import pytest
from omegaplus_engine.auth.principal import (
    AccessTokenAuthenticator, AccountMembership, AccountReadAuthorizer, AuthenticatedPrincipal,
)

class Verifier:
    def __init__(self, claims): self.claims = claims
    def verify(self, token):
        if token != "signed-token": raise ValueError("signature rejected")
        return self.claims

def valid_claims(**updates):
    claims = {
        "iss": "https://identity.example.test", "sub": "user-42",
        "aud": ["omegaplus-api"], "exp": 2000, "nbf": 900,
        "account_memberships": [{"account_id": "acct-a", "roles": ["viewer"]}],
    }
    claims.update(updates)
    return claims

def authenticator(claims):
    return AccessTokenAuthenticator(
        verifier=Verifier(claims), issuer="https://identity.example.test",
        audience="omegaplus-api", clock=lambda: 1000,
    )

def test_authentication_normalizes_verified_identity_and_membership():
    principal = authenticator(valid_claims()).authenticate("signed-token")
    assert principal.subject == "user-42"
    assert principal.roles_for("acct-a") == frozenset({"viewer"})
    assert principal.roles_for("acct-b") == frozenset()

@pytest.mark.parametrize("claims", [
    valid_claims(iss="https://attacker.test"), valid_claims(aud=["other-api"]),
    valid_claims(exp=1000), valid_claims(nbf=1001), valid_claims(sub=""),
    valid_claims(exp=True), valid_claims(exp=float("nan")), valid_claims(nbf=float("inf")),
    valid_claims(account_memberships=[{"account_id": "acct-a", "roles": []}]),
])
def test_invalid_claims_are_rejected(claims):
    with pytest.raises(PermissionError): authenticator(claims).authenticate("signed-token")

def test_invalid_signature_is_rejected():
    with pytest.raises(PermissionError, match="invalid access token"):
        authenticator(valid_claims()).authenticate("forged-token")

def test_missing_token_is_rejected():
    with pytest.raises(PermissionError, match="missing bearer token"):
        authenticator(valid_claims()).authenticate(" ")

class Directory:
    def __init__(self, principal): self.principal = principal
    def get(self, principal_id):
        return self.principal if self.principal and self.principal.subject == principal_id else None

def test_account_authorizer_is_account_scoped_and_default_deny():
    principal = AuthenticatedPrincipal(
        subject="user-42", issuer="issuer", audience="audience", expires_at=2000,
        memberships=(AccountMembership("acct-a", ("viewer",)),),
    )
    policy = AccountReadAuthorizer(directory=Directory(principal), clock=lambda: 1000)
    base = dict(principal_id="user-42", resource="forecast_history",
                market_id="over_2_5", candidate_id="champion")
    assert policy.can_read(account_id="acct-a", **base) is True
    assert policy.can_read(account_id="acct-b", **base) is False
    assert policy.can_read(account_id="acct-a", **{**base, "resource": "settlement_write"}) is False
    assert AccountReadAuthorizer(directory=Directory(None)).can_read(account_id="acct-a", **base) is False


def test_authorizer_rejects_expired_principal():
    principal = AuthenticatedPrincipal(
        subject="user-42", issuer="issuer", audience="audience", expires_at=999,
        memberships=(AccountMembership("acct-a", ("viewer",)),),
    )
    policy = AccountReadAuthorizer(directory=Directory(principal), clock=lambda: 1000)
    assert policy.can_read(
        principal_id="user-42", account_id="acct-a", resource="forecast_history",
        market_id="over_2_5", candidate_id="champion",
    ) is False
