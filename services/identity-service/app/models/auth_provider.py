from enum import StrEnum


class AuthProvider(StrEnum):
    LOCAL = "local"
    AD = "ad"
    LDAP = "ldap"
    SSO = "sso"

    @property
    def is_directory(self) -> bool:
        return self in (AuthProvider.AD, AuthProvider.LDAP)

    @property
    def is_federated(self) -> bool:
        return self is not AuthProvider.LOCAL
