from __future__ import annotations


class PsnAuthError(Exception):
    pass


class MutationNotAllowedError(Exception):
    pass


class NoPendingFriendRequestError(Exception):
    pass
