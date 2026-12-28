"""SSH key management for cluster provisioning."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..services.audit_logger import AuditLogger
from ..services.rbac_catalog import has_capability
from ..services.ssh_keys import SSHKeyError, generate_ssh_key, list_ssh_keys

router = APIRouter(prefix="/ssh-keys", tags=["ssh-keys"])


class GenerateSSHKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)


def _require_provisioner(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if user is None:
        # Only reachable when ENABLE_AUTH=false.
        return {}
    if not has_capability(user.get("access_mode") or "full", user.get("capabilities") or [], "cluster.create"):
        raise HTTPException(status_code=403, detail="Missing capability: cluster.create")
    return user


@router.get("")
def get_ssh_keys(request: Request):
    _require_provisioner(request)
    return {"keys": list_ssh_keys()}


@router.post("", status_code=201)
def create_ssh_key(body: GenerateSSHKeyRequest, request: Request):
    user = _require_provisioner(request)
    try:
        key = generate_ssh_key(body.name)
    except SSHKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not generate SSH key: {exc}")
    AuditLogger.log_user_action(
        action="ssh_key_generated",
        user={"id": user.get("id"), "username": user.get("username"), "email": user.get("email")},
        request=request,
        status="success",
        details={"name": key["name"], "fingerprint": key["fingerprint"]},
    )
    return key
