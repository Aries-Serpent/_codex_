#!/usr/bin/env python3
"""Shared GitHub write-capable helper for repo mutation workflows.

This module centralizes the write-vs-read decision so that workflows that post
comments, create discussions, dispatch workflows, or update repo variables run
through the same token selection policy instead of ad hoc inline fallbacks.

The repository contract is:
- read-only actions may use github.token
- write-capable actions must resolve through the canonical token chain in
  scripts.ci._token_resolver
- variable/workflow/admin writes must prefer CODEX_MASTER_KEY or CODEX_BACKUP_KEY
- PR/issue comment posting may use GH_TOKEN when appropriate, but must be
  explicit and auditable
"""

from __future__ import annotations

from typing import Any

from scripts.ci._token_resolver import (
    CredentialResolution,
    resolve_credential,
)

CANONICAL_WRITE_CHAIN = (
    "CODEX_MASTER_KEY",
    "CODEX_BACKUP_KEY",
    "COPILOT_GITHUB_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
)

ADMIN_WRITE_OPERATIONS = {
    "repo_variable_write",
    "workflow_dispatch",
    "workflow_approval",
    "admin_write",
}

COMMENT_OPERATIONS = {"pr_comment", "issue_comment", "discussion_comment"}
DISCUSSION_OPERATIONS = {"discussion_write", "discussion_comment"}
PULL_REQUEST_WRITE_OPERATIONS = {"pull_request_write"}
VALID_OPERATIONS = (
    ADMIN_WRITE_OPERATIONS
    | COMMENT_OPERATIONS
    | DISCUSSION_OPERATIONS
    | PULL_REQUEST_WRITE_OPERATIONS
)


def _effective_token_chain(operation: str) -> tuple[str, ...]:
    """Return the allowable token sources for a given operation."""
    if operation in ADMIN_WRITE_OPERATIONS:
        return ("CODEX_MASTER_KEY", "CODEX_BACKUP_KEY")
    if operation in DISCUSSION_OPERATIONS:
        return CANONICAL_WRITE_CHAIN
    if operation in COMMENT_OPERATIONS:
        return CANONICAL_WRITE_CHAIN
    return CANONICAL_WRITE_CHAIN


def _validate_operation(operation: str) -> None:
    if operation not in VALID_OPERATIONS:
        raise ValueError(f"Unsupported GitHub operation '{operation}'.")


def resolve_github_token(
    operation: str = "pr_comment", repository: str | None = None
) -> tuple[str, str]:
    """Resolve the correct token for a GitHub operation.

    This helper intentionally delegates to the canonical repository token resolver
    in scripts.ci._token_resolver so the write contract stays centralized and
    auditable.

    Args:
        operation: A write/read capability name such as "pr_comment",
            "discussion_comment", "workflow_dispatch", or "repo_variable_write".

    Returns:
        A tuple of (token_value, token_source_name).

    Raises:
        ValueError: when the operation is unsupported or requires a stronger
            token than the current environment provides.
    """
    _validate_operation(operation)
    try:
        resolved = resolve_github_auth(operation, repository=repository)
    except Exception as exc:
        raise ValueError(
            f"No suitable GitHub token is available for operation '{operation}'. "
            "Set CODEX_MASTER_KEY or CODEX_BACKUP_KEY for elevated writes."
        ) from exc
    return resolved.token, resolved.source


def resolve_github_auth(
    operation: str = "pr_comment", repository: str | None = None
) -> CredentialResolution:
    """Resolve validated, operation-specific GitHub authentication."""
    _validate_operation(operation)
    if repository is None:
        return resolve_credential(operation)
    return resolve_credential(operation, repository=repository)


def build_auth_headers(token: str | None = None, operation: str = "pr_comment") -> dict[str, str]:
    """Return GitHub REST authorization headers for a given token."""
    effective_token, _ = ensure_write_capability(operation, token)
    return {
        "Authorization": f"token {effective_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "codex-github-write-helper/1.0",
    }


def build_pr_comment_request(repo: str, issue_number: int, body: str) -> dict[str, Any]:
    """Return a canonical PR/issue comment payload for GitHub REST API calls."""
    return {
        "method": "POST",
        "path": f"/repos/{repo}/issues/{issue_number}/comments",
        "payload": {"body": body},
        "operation": "pr_comment",
    }


def build_discussion_comment_request(discussion_id: str, body: str) -> dict[str, Any]:
    """Return a canonical GraphQL discussion comment payload."""
    return {
        "operation": "discussion_comment",
        "graphql": {
            "query": """
mutation AddDiscussionComment($discussionId: ID!, $body: String!) {
  addDiscussionComment(input: {discussionId: $discussionId, body: $body}) {
    comment { id url body }
  }
}
""",
            "variables": {"discussionId": discussion_id, "body": body},
        },
    }


def build_workflow_dispatch_request(
    repo: str, workflow_id: str, ref: str, **inputs: Any
) -> dict[str, Any]:
    """Return a canonical workflow-dispatch payload consistent with this repo."""
    payload = {"ref": ref, "inputs": inputs}
    return {
        "method": "POST",
        "path": f"/repos/{repo}/actions/workflows/{workflow_id}/dispatches",
        "payload": payload,
        "operation": "workflow_dispatch",
    }


def ensure_write_capability(operation: str, token: str | None = None) -> tuple[str, str]:
    """Validate that the selected token is acceptable for the operation."""
    resolved = resolve_github_auth(operation)
    if token is not None and token != resolved.token:
        raise ValueError(
            f"Token supplied for operation '{operation}' is not the validated "
            "canonical credential."
        )
    return resolved.token, resolved.source


__all__ = [
    "ADMIN_WRITE_OPERATIONS",
    "COMMENT_OPERATIONS",
    "DISCUSSION_OPERATIONS",
    "PULL_REQUEST_WRITE_OPERATIONS",
    "VALID_OPERATIONS",
    "CANONICAL_WRITE_CHAIN",
    "build_auth_headers",
    "build_discussion_comment_request",
    "build_pr_comment_request",
    "build_workflow_dispatch_request",
    "ensure_write_capability",
    "resolve_github_auth",
    "resolve_github_token",
]
