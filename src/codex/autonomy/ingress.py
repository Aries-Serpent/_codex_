"""Compatibility import for the governance ingress domain."""

from .governance.ingress import IngressDecision, IngressEvent, IngressGateway, IngressResult

__all__ = ["IngressDecision", "IngressEvent", "IngressGateway", "IngressResult"]
