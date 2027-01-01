"""Who may connect to finch.

On your own computer: any program on it, and nobody else. That needs no setup.

To host finch for others, give each person or agent a token, and say which
address they use:

    python access.py alice        prints alice's token, and a line for the file
    python finch_server.py --tokens tokens.txt --public-host finch.example.com

The file holds one "name hash" line for each token. A hash can't be turned back
into its token, so someone who reads the file still can't connect. To cancel a
token, delete its line and restart the server.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sys
from pathlib import Path

from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

NAME = re.compile(r"[A-Za-z0-9._-]{1,50}")
HASH = re.compile(r"[0-9a-f]{64}")
HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?")


# Where a request carries the name its token belongs to.
USER = "finch.user"


class AccessError(Exception):
    pass


def allowed_addresses(public_host: str | None = None) -> TransportSecuritySettings:
    """The names finch may be reached under.

    This stops a website open in the user's browser from reaching the server
    (DNS rebinding). The library does this by itself only when listening on
    127.0.0.1, and in a container the server has to listen on 0.0.0.0.
    """
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = [f"http://{host}" for host in hosts]
    if public_host:
        if not HOST.fullmatch(public_host):
            raise AccessError(f"not a host name: {public_host!r} (write it like finch.example.com)")
        hosts += [public_host, f"{public_host}:*"]
        origins += [f"https://{public_host}", f"https://{public_host}:*"]
    return TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)


def hash_token(token: str) -> str:
    # Tokens are long and random, so unlike a password, one can't be guessed
    # from a plain hash.
    return hashlib.sha256(token.encode()).hexdigest()


def read_tokens(path: str | Path) -> dict[str, str]:
    """The name for each token's hash. A mistake is an error, never skipped."""
    if Path(path).is_dir():
        # What Docker makes when the file it should share isn't there.
        raise AccessError(f"{path} is a folder. If Docker made it because your tokens file was "
                          "missing, delete the folder, create the file, and start again")
    try:
        lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise AccessError(f"can't read the tokens: {error}") from None
    names: dict[str, str] = {}
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        # The line itself isn't shown: it may be a token pasted by mistake.
        parts = line.split()
        if len(parts) != 2 or not NAME.fullmatch(parts[0]) or not HASH.fullmatch(parts[1]):
            raise AccessError(f"{path}, line {number}: expected a name and a hash")
        name, hash = parts
        if name in names.values() or hash in names:
            raise AccessError(f"{path}, line {number}: this name or token is already listed")
        names[hash] = name
    if not names:
        raise AccessError(f"{path} lists no tokens, so nobody could connect")
    return names


class RequireToken:
    """Refuses every request without a listed token, whatever its path.

    The one exception is GET /health, which tells nothing but whether finch
    works. It goes around the whole app, so a route added later is covered too.
    """

    def __init__(self, app, names: dict[str, str]):
        self.app = app
        self.names = names

    async def __call__(self, scope, receive, send):
        # Starting and stopping the server; not a request.
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] == "http" and (scope["method"], scope["path"]) == ("GET", "/health"):
            return await self.app(scope, receive, send)
        scheme, _, token = Headers(scope=scope).get("authorization", "").partition(" ")
        name = self.names.get(hash_token(token.strip()))
        if scheme.lower() != "bearer" or name is None:
            refusal = JSONResponse({"error": "this finch needs a valid token"}, 401,
                                   {"WWW-Authenticate": "Bearer"})
            return await refusal(scope, receive, send)
        await self.app({**scope, USER: name}, receive, send)


def user_of(request) -> str:
    """Whose token a request carried, or nothing if none was needed."""
    return request.scope.get(USER, "") if request is not None else ""


def main() -> None:
    if len(sys.argv) != 2 or not NAME.fullmatch(sys.argv[1]):
        sys.exit("usage: python access.py NAME   (letters, digits, '.', '_' and '-')")
    token = "finch_" + secrets.token_urlsafe(32)
    print(f"Token for {sys.argv[1]}. It is shown only now, so give it to them safely:\n")
    print(f"  {token}\n")
    print("Line for the tokens file:\n")
    print(f"  {sys.argv[1]} {hash_token(token)}")


if __name__ == "__main__":
    main()
