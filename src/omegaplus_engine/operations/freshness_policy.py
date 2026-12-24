"""Exact-scope freshness policies; no implicit defaults or SLO claims."""
from __future__ import annotations
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Iterable, Mapping
from types import MappingProxyType
from types import MappingProxyType
from .status import StatusObservation, render_status_observation

def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime): raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None: raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)

@dataclass(frozen=True, slots=True)
class FreshnessPolicy:
    policy_id: str
    version: int
    source: str
    operation: str
    scope: Mapping[str, str]
    freshness_seconds: int
    valid_from_utc: datetime
    evidence_ref: str
    policy_status: str = "provisional"
    valid_until_utc: datetime | None = None
    approved_by: str | None = None
    approval_ref: str | None = None

    def __post_init__(self):
        for field in ("policy_id","source","operation","evidence_ref"):
            value=getattr(self,field)
            if not isinstance(value,str) or not value.strip(): raise ValueError(f"{field} must be a non-empty string")
        if isinstance(self.version,bool) or not isinstance(self.version,int) or self.version<1: raise ValueError("version must be a positive integer")
        if isinstance(self.freshness_seconds,bool) or not isinstance(self.freshness_seconds,int) or self.freshness_seconds<=0: raise ValueError("freshness_seconds must be a positive integer")
        if self.policy_status not in {"provisional","approved"}: raise ValueError("policy_status must be provisional or approved")
        if not isinstance(self.scope,Mapping) or not self.scope or any(not isinstance(k,str) or not k.strip() or not isinstance(v,str) or not v.strip() for k,v in self.scope.items()): raise ValueError("scope must contain non-empty string keys and values")
        start=_utc(self.valid_from_utc,"valid_from_utc"); object.__setattr__(self,"valid_from_utc",start)
        if self.valid_until_utc is not None:
            end=_utc(self.valid_until_utc,"valid_until_utc")
            if end<=start: raise ValueError("valid_until_utc must be later than valid_from_utc")
            object.__setattr__(self,"valid_until_utc",end)
        if self.policy_status=="approved":
            if not isinstance(self.approved_by,str) or not self.approved_by.strip(): raise ValueError("approved policies require approved_by")
            if not isinstance(self.approval_ref,str) or not self.approval_ref.strip(): raise ValueError("approved policies require approval_ref")
        elif self.approved_by is not None or self.approval_ref is not None: raise ValueError("provisional policies cannot carry approval metadata")
        object.__setattr__(self,"scope",MappingProxyType(dict(self.scope)))

class FreshnessPolicyRegistry:
    def __init__(self, policies: Iterable[FreshnessPolicy]=()):
        items=tuple(policies)
        if any(not isinstance(p,FreshnessPolicy) for p in items): raise TypeError("policies must contain FreshnessPolicy values")
        keys=[(p.policy_id,p.version) for p in items]
        if len(keys)!=len(set(keys)): raise ValueError("duplicate freshness policy id/version")
        self._policies=items

    def resolve(self, *, source: str, operation: str, scope: Mapping[str,str], at_utc: datetime) -> FreshnessPolicy:
        at=_utc(at_utc,"at_utc")
        if not isinstance(source,str) or not source.strip() or not isinstance(operation,str) or not operation.strip(): raise ValueError("source and operation must be non-empty strings")
        if not isinstance(scope,Mapping) or not scope: raise ValueError("scope must be a non-empty mapping")
        matches=[p for p in self._policies if p.source==source and p.operation==operation and dict(p.scope)==dict(scope) and p.valid_from_utc<=at and (p.valid_until_utc is None or at<p.valid_until_utc)]
        if not matches: raise LookupError("no active freshness policy matches this exact source, operation and scope")
        if len(matches)!=1: raise LookupError("multiple active freshness policies match; policy selection is ambiguous")
        return matches[0]

    def render(self, observation: StatusObservation, *, operation: str, now_utc: datetime) -> dict[str,object]:
        if not isinstance(observation,StatusObservation): raise TypeError("observation must be a StatusObservation")
        policy=self.resolve(source=observation.source,operation=operation,scope=observation.scope,at_utc=now_utc)
        result=render_status_observation(replace(observation,freshness_seconds=policy.freshness_seconds),now_utc=now_utc)
        result["freshness_policy"]={"policy_id":policy.policy_id,"version":policy.version,"status":policy.policy_status,"evidence_ref":policy.evidence_ref,"approved_by":policy.approved_by,"approval_ref":policy.approval_ref,"operation":policy.operation,"scope":dict(policy.scope)}
        return result
