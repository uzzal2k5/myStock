from fastapi import APIRouter, Depends
from tenant_auth import require_permission

from app.routes import vault_controllers as c
from app.schemas.vault_dtos import AuditPage, CredentialPage, CredentialResponse, RevealResponse

router = APIRouter(prefix="/api/v1/vault", tags=["vault"])


def perm(action: str) -> list:
    return [Depends(require_permission("vault", action))]


router.add_api_route("/credentials", c.list_credentials, methods=["GET"], response_model=CredentialPage,
                     dependencies=perm("read"))
router.add_api_route("/credentials", c.create_credential, methods=["POST"], status_code=201,
                     response_model=CredentialResponse, dependencies=perm("write"))
router.add_api_route("/credentials/{vault_id}", c.get_credential, methods=["GET"],
                     response_model=CredentialResponse, dependencies=perm("read"))
router.add_api_route("/credentials/{vault_id}/reveal", c.reveal_credential, methods=["POST"],
                     response_model=RevealResponse, dependencies=perm("reveal"))
router.add_api_route("/credentials/{vault_id}", c.update_credential, methods=["PATCH"],
                     response_model=CredentialResponse, dependencies=perm("write"))
router.add_api_route("/credentials/{vault_id}", c.delete_credential, methods=["DELETE"], status_code=204,
                     dependencies=perm("delete"))
router.add_api_route("/audit-logs", c.audit_logs, methods=["GET"], response_model=AuditPage,
                     dependencies=perm("audit"))

PUBLIC_PATHS: set[str] = set()
