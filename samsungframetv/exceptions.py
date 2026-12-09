"""
SamsungTVWS - Samsung Smart TV WS API wrapper

Copyright (C) 2019 DSR! <xchwarze@gmail.com>

SPDX-License-Identifier: LGPL-3.0
"""

import asyncio
from enum import IntEnum
from typing import Any, Dict, Optional, Type


class ConnectionFailure(Exception):
    """Error during connection."""

    pass


class UnauthorizedError(ConnectionFailure):
    """Error from ms.channel.unauthorized event."""

    pass


class ChannelTimeoutError(ConnectionFailure):
    """ms.channel.timeOut: the TV did not accept the connection.

    Usually the token is missing or belongs to another TV, or Allow was not pressed on the TV.
    Delete the token file and connect again to pair.
    """

    pass


class ResponseError(Exception):
    """Error in response."""

    pass


class ArtErrorCode(IntEnum):
    """
    error_code values the art app sends with an 'error' event, from the decompiled art app
    (MobileErrorCode). The numbers are the same on art API 2.03 (2021), 4.3.4.0 and 6.0 (2022)
    """

    SYSTEM_FAIL = -1
    NO_PERMISSION = -2
    NO_MEMORY = -3
    FILE_NOT_FOUND = -4
    DB_ERROR = -5
    REQUEST_PARSE_FAIL = -6
    INVALID_PARAMETER = -7
    SSO_REQUIRED = -8
    NOT_SUPPORTED_API = -9
    TEMPORARILY_UNAVAILABLE = -10
    INSUFFICIENT_SPACE = -11
    CHECKOUT_IN_PROGRESS = -12
    PREVIEW_NOT_STARTED = -13
    INSUFFICIENT_SYSTEM_SPACE = -14


ART_ERROR_DESCRIPTIONS: Dict[ArtErrorCode, str] = {
    ArtErrorCode.SYSTEM_FAIL: "the TV failed to carry out the request",
    ArtErrorCode.NO_PERMISSION: "the Frame terms and conditions have not been accepted on the TV (art API 6.0)",
    ArtErrorCode.NO_MEMORY: "out of memory",
    ArtErrorCode.FILE_NOT_FOUND: "file not found",
    ArtErrorCode.DB_ERROR: "the TV could not read its art database",
    ArtErrorCode.REQUEST_PARSE_FAIL: "the TV could not read the request, or a required field is missing",
    ArtErrorCode.INVALID_PARAMETER: "a value in the request is not valid, eg an unknown content_id or matte_id",
    ArtErrorCode.SSO_REQUIRED: "sign in to a Samsung account on the TV first",
    ArtErrorCode.NOT_SUPPORTED_API: "this TV does not support the request",
    ArtErrorCode.TEMPORARILY_UNAVAILABLE: "the art app is busy or not ready yet, try again shortly",
    ArtErrorCode.INSUFFICIENT_SPACE: "My Photos storage is full, delete some photos",
    ArtErrorCode.CHECKOUT_IN_PROGRESS: "a purchase or subscription change is in progress",
    ArtErrorCode.PREVIEW_NOT_STARTED: "no preview is running",
    ArtErrorCode.INSUFFICIENT_SYSTEM_SPACE: "the TV's system storage is full",
}


class ThumbnailUnavailableError(ResponseError, asyncio.IncompleteReadError):
    """The TV closed the transfer socket without sending a thumbnail.

    Seen for some Art Store items (SAM-...): the same item fails every time on one TV
    and can work on another. Also an asyncio.IncompleteReadError, which is what
    get_thumbnail() raised for these before.
    """

    def __init__(self, content_id: object = None) -> None:
        asyncio.IncompleteReadError.__init__(self, b"", 4)
        self.content_id = content_id
        self.args = ("TV sent no thumbnail for {}".format(content_id),)

    def __str__(self) -> str:
        return str(self.args[0])


class ArtError(ResponseError):
    """
    The art app answered a request with an error. code is the TV's error_code as an int, error the
    ArtErrorCode for it (None if the number is not known), request the request name and request_id
    its id. Still a ResponseError, and the message still says 'request failed with error number <code>'
    """

    def __init__(
        self,
        code: int,
        request: Optional[str] = None,
        request_id: Optional[str] = None,
        request_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.code = code
        self.request = request
        self.request_id = request_id
        self.request_data = request_data or {}
        try:
            self.error: Optional[ArtErrorCode] = ArtErrorCode(code)
        except ValueError:
            self.error = None
        message = "{} request failed with error number {}".format(request, code)
        if self.error is not None:
            message += " ({}: {})".format(self.error.name, ART_ERROR_DESCRIPTIONS[self.error])
        super().__init__(message)


class ArtPermissionError(ArtError):
    """-2 NO_PERMISSION (Frame terms not accepted) or -8 SSO_REQUIRED (not signed in to a Samsung account)"""


class ArtInvalidRequestError(ArtError):
    """-6 REQUEST_PARSE_FAIL or -7 INVALID_PARAMETER: the TV did not accept the request as sent"""


class ArtNotSupportedError(ArtError):
    """
    -9 NOT_SUPPORTED_API. Only art API 2.03 (2021) and older send it, 2022 Frames do not answer
    requests they don't know, so those raise ArtRequestTimeoutError instead
    """


class ArtTemporarilyUnavailableError(ArtError):
    """-10 TEMPORARILY_UNAVAILABLE or -12 CHECKOUT_IN_PROGRESS: the art app is busy, try again later"""


class ArtStorageFullError(ArtError):
    """-11 INSUFFICIENT_SPACE (My Photos full) or -14 INSUFFICIENT_SYSTEM_SPACE"""


_ART_ERROR_CLASSES: Dict[int, Type[ArtError]] = {
    ArtErrorCode.NO_PERMISSION: ArtPermissionError,
    ArtErrorCode.SSO_REQUIRED: ArtPermissionError,
    ArtErrorCode.REQUEST_PARSE_FAIL: ArtInvalidRequestError,
    ArtErrorCode.INVALID_PARAMETER: ArtInvalidRequestError,
    ArtErrorCode.NOT_SUPPORTED_API: ArtNotSupportedError,
    ArtErrorCode.TEMPORARILY_UNAVAILABLE: ArtTemporarilyUnavailableError,
    ArtErrorCode.CHECKOUT_IN_PROGRESS: ArtTemporarilyUnavailableError,
    ArtErrorCode.INSUFFICIENT_SPACE: ArtStorageFullError,
    ArtErrorCode.INSUFFICIENT_SYSTEM_SPACE: ArtStorageFullError,
}


def art_error(
    code: Any,
    request: Optional[str] = None,
    request_id: Optional[str] = None,
    request_data: Optional[Dict[str, Any]] = None,
) -> ArtError:
    """the ArtError subclass for an error_code, which the TV sends as a string, eg '-7'"""
    try:
        number = int(code)
    except (TypeError, ValueError):
        number = ArtErrorCode.SYSTEM_FAIL
    return _ART_ERROR_CLASSES.get(number, ArtError)(number, request, request_id, request_data)


class HttpApiError(Exception):
    """Error using HTTP API."""

    pass


class MessageError(Exception):
    """Error from ms.error event."""

    pass
    
class TimeoutError(Exception):
    """Websocket time out."""

    pass


class ArtRequestTimeoutError(TimeoutError, AssertionError):
    """The TV did not answer an art request in time.

    Also an AssertionError, because art calls that got no answer have always raised one.
    """

    pass


class ArtServiceUnavailableError(ArtRequestTimeoutError):
    """The art service stopped answering, requests fail fast until it recovers.

    Also an AssertionError, because art calls that got no answer have always raised one.
    """

    pass
