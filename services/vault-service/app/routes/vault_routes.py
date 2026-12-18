from fastapi import APIRouter, Depends

from app.core.dependencies import vault_permission
from app.routes import vault_controllers as c
from app.schemas.vault_dtos import AuditPage, CredentialPage, CredentialResponse, Recipient, RevealResponse

router = APIRouter(prefix="/api/v1/vault", tags=["vault"])


def perm(action: str) -> list:
    return [Depends(vault_permission(action))]


# Role, ownership and Global/Private visibility are checked in the use cases on top of these guards.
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
router.add_api_route("/credentials/{vault_id}/shares", c.share_credential, methods=["POST"],
                     response_model=CredentialResponse, dependencies=perm("write"))
router.add_api_route("/credentials/{vault_id}/shares/{user_id}", c.unshare_credential, methods=["DELETE"],
                     response_model=CredentialResponse, dependencies=perm("write"))
router.add_api_route("/share-recipients", c.share_recipients, methods=["GET"], response_model=list[Recipient],
                     dependencies=perm("write"))
router.add_api_route("/audit-logs", c.audit_logs, methods=["GET"], response_model=AuditPage,
                     dependencies=perm("audit"))

PUBLIC_PATHS: set[str] = set()
