"""
Checking that a link somebody pasted is actually openable by somebody else.

The problem this solves is mundane and constant: a student finishes a project,
pastes a Google Drive link to the demonstration video, and the mentor who has
to confirm the work sees "You need access". The student cannot see this,
because their own browser is signed in as the owner. Evidence nobody else can
open is not evidence, and the person who finds out is always the wrong person.

So FORGE opens the link itself, signed in as nobody, and reports what an
outsider would actually get.

Two things make this harder than one request.

**Sharing walls return 200.** Google Drive, Dropbox, OneDrive and Notion do
not answer a private link with 403. They answer with a perfectly valid HTML
page that says "Request access". Status code alone is useless here, so the
first bytes of the body are examined for the fingerprints of a sign-in wall.

**The server is fetching an attacker-chosen URL.** That is a server-side
request forgery primitive, and on this host it would be pointed at the
Droplet's own metadata service or at the twenty other sites sharing the
machine. Every resolved address is therefore checked against the private
ranges before a connection is made, and again on each redirect, because a
public hostname can resolve to 127.0.0.1 and a public URL can redirect to
one. See `_guard_address`.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.connection import create_connection as _urllib3_create_connection

logger = logging.getLogger("forge.linkcheck")

#: How long the whole check may take. Somebody is waiting on this inside a
#: request, so it is short. A slow host is reported as unknown rather than
#: broken -- being slow is not the same as being private.
CONNECT_TIMEOUT = 4.0
READ_TIMEOUT = 6.0

#: How much of the body to read. Enough to catch a sign-in wall in the opening
#: markup, little enough that pointing FORGE at a large file costs nothing.
SNIFF_BYTES = 24_000

MAX_REDIRECTS = 5

#: Sent so that the far end sees an honest, identifiable client. Several
#: services behave differently for an unknown agent, and a platform that
#: fetches links on its members' behalf should say who it is.
USER_AGENT = (
    "FORGE-LinkCheck/1.0 (+https://forge-api.zafrika.com; "
    "checks that shared evidence links are publicly readable)"
)


class Status:
    """What an outsider would get. Mirrored by `Artefact.LinkStatus`."""

    OK = "ok"
    SIGN_IN_REQUIRED = "sign_in_required"
    NOT_FOUND = "not_found"
    UNREACHABLE = "unreachable"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CheckResult:
    status: str
    detail: str
    http_status: int | None = None
    final_url: str = ""
    content_type: str = ""

    @property
    def is_openable(self) -> bool:
        return self.status == Status.OK


# ---------------------------------------------------------------------------
# Sign-in wall detection
# ---------------------------------------------------------------------------

#: Markers that appear in the HTML a sharing service returns when the link is
#: private. Matched case-insensitively against the start of the body.
#:
#: Kept as plain strings rather than a clever heuristic because the failure
#: modes point in opposite directions: a missed marker tells a student their
#: private link is fine, which is the whole bug this module exists to prevent,
#: while a false positive only tells them to double-check a link that works.
#: Specific strings, honestly maintained, beat a scoring function nobody can
#: reason about.
SIGN_IN_MARKERS = (
    "you need access",
    "request access",
    "sign in to continue",
    "sign in - google accounts",
    "you need permission",
    "ask for access, or switch to an account with access",
    "this file is private",
    "log in to view",
    "please log in",
    "restricted access",
    "permission denied",
    "access denied",
    "enter your password to continue",
    "this page is private",
    "not authorized to view",
)

#: Hosts a redirect lands on when the real answer is "sign in first".
SIGN_IN_HOSTS = (
    "accounts.google.com",
    "login.microsoftonline.com",
    "login.live.com",
    "www.dropbox.com/login",
    "github.com/login",
    "www.notion.so/login",
    "id.atlassian.com",
    "auth0.com",
    "okta.com",
)


def _looks_like_a_sign_in_wall(body: str, final_url: str) -> bool:
    lowered = body.lower()
    if any(marker in lowered for marker in SIGN_IN_MARKERS):
        return True
    return any(host in final_url.lower() for host in SIGN_IN_HOSTS)


# ---------------------------------------------------------------------------
# SSRF guard
# ---------------------------------------------------------------------------

def _is_forbidden_address(host: str) -> bool:
    """
    Is this address one the server must not be made to connect to?

    Everything that is not a routable public address is refused: loopback,
    the RFC1918 ranges, link-local (which is where cloud metadata services
    live, at 169.254.169.254), multicast, reserved space, and the IPv6
    equivalents including IPv4-mapped forms like ::ffff:127.0.0.1.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False  # a hostname; resolution is guarded separately

    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped

    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def _resolve(hostname: str, port: int) -> list[str]:
    """Every address this hostname resolves to, v4 and v6."""
    try:
        infos = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return []
    return [info[4][0] for info in infos]


def _guard_address(url: str) -> tuple[str, str] | None:
    """
    Refuse a URL that points inside the network.

    Returns `(status, reason)` on refusal, or None to proceed. The status is
    carried out rather than fixed at BLOCKED because the reasons are not the
    same kind of thing: a hostname that does not resolve is an ordinary typo
    and should read like one, while a hostname that resolves to 10.0.0.5 is
    an attempt to make the server fetch something it should not.

    Resolution happens here and the result is checked before any connection.
    That is still not airtight on its own -- a hostname can resolve to a
    public address now and a private one when requests connects a moment
    later, the classic DNS-rebinding race -- which is why `_PinnedAdapter`
    re-checks on each redirect and `_checked_create_connection` re-checks at
    the socket.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return (Status.BLOCKED,
                f"Only http and https links can be checked, not '{parsed.scheme}'.")
    if not parsed.hostname:
        return Status.BLOCKED, "That link has no host in it."

    host = parsed.hostname
    if _is_forbidden_address(host):
        return (Status.BLOCKED,
                "That address is inside a private network, so nobody else "
                "could open it.")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    resolved = _resolve(host, port)
    if not resolved:
        return (Status.NOT_FOUND,
                f"There is no such domain as '{host}'. Check the spelling.")
    if any(_is_forbidden_address(address) for address in resolved):
        return (Status.BLOCKED,
                f"'{host}' resolves to an address inside a private network, so "
                f"nobody outside could open it.")
    return None


class _PinnedAdapter(HTTPAdapter):
    """
    Connect only to addresses that passed the guard.

    Without this, the guard resolves a hostname, approves it, and then
    `requests` resolves the same hostname again when it connects -- and a
    hostname whose DNS record flips between the two lookups sends the
    connection somewhere the guard never saw. Pinning the check to the
    connection closes that window: the socket layer re-runs the same test on
    whatever address it is about to dial.
    """

    def send(self, request, **kwargs):
        refusal = _guard_address(request.url)
        if refusal:
            # Reached on a redirect: the first URL was fine and the location
            # it points at is not. Surfaced as blocked whatever the reason,
            # because by this point somebody is steering us.
            raise _BlockedAddress(refusal[1])
        return super().send(request, **kwargs)


class _BlockedAddress(requests.exceptions.RequestException):
    """Raised when a request would reach inside the network."""


def _checked_create_connection(address, *args, **kwargs):
    """
    The last gate, at the socket.

    urllib3 calls this with the resolved address it is about to dial, so a
    private address reaching this point is refused no matter how it got here
    -- a rebind between guard and connect, a redirect the guard missed, or a
    future change to the code above.
    """
    host, port = address[0], address[1]
    for info in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP):
        if _is_forbidden_address(info[4][0]):
            raise OSError(f"refusing to connect to private address {info[4][0]}")
    return _urllib3_create_connection(address, *args, **kwargs)


def _session() -> requests.Session:
    session = requests.Session()
    session.max_redirects = MAX_REDIRECTS
    session.headers.update({
        "User-Agent": USER_AGENT,
        # Ask for a page rather than a download. Several services serve a
        # sharing wall to a browser and a 403 to anything else.
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en",
    })
    adapter = _PinnedAdapter(max_retries=0)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    # Credentials must never be sent. The whole question is what somebody
    # with no relationship to this link would see.
    session.trust_env = False
    return session


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

def normalise(url: str) -> str:
    """Trim, and drop a fragment -- the server never sees one anyway."""
    parsed = urlparse(url.strip())
    return urlunparse(parsed._replace(fragment=""))


def check_link(url: str) -> CheckResult:
    """
    Open `url` as an anonymous visitor and report what they would get.

    Never raises. Anything unexpected is reported as `UNKNOWN`, because this
    runs while somebody is waiting to attach evidence and a checker that can
    fail the request is worse than one that occasionally says "not sure".
    """
    url = normalise(url)
    refusal = _guard_address(url)
    if refusal:
        return CheckResult(*refusal)

    import urllib3.util.connection as _conn

    previous = _conn.create_connection
    _conn.create_connection = _checked_create_connection
    try:
        with _session() as session:
            response = session.get(
                url, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                allow_redirects=True, stream=True,
            )
            body = ""
            content_type = response.headers.get("Content-Type", "")
            if "text" in content_type or "html" in content_type or not content_type:
                try:
                    body = response.raw.read(SNIFF_BYTES, decode_content=True).decode(
                        response.encoding or "utf-8", errors="replace")
                except Exception:  # noqa: BLE001 - a body we cannot read is not fatal
                    body = ""
            response.close()
            return _interpret(response.status_code, body, response.url, content_type)
    except _BlockedAddress as blocked:
        return CheckResult(Status.BLOCKED, str(blocked))
    except requests.exceptions.TooManyRedirects:
        return CheckResult(
            Status.UNREACHABLE,
            "That link redirects in a loop, so it never arrives anywhere.",
        )
    except requests.exceptions.SSLError:
        return CheckResult(
            Status.UNREACHABLE,
            "That site's security certificate could not be verified, so a browser "
            "would warn anyone opening it.",
        )
    except requests.exceptions.Timeout:
        return CheckResult(
            Status.UNKNOWN,
            "That link did not respond in time. It may simply be slow -- try "
            "checking it again.",
        )
    except requests.exceptions.RequestException as error:
        logger.info("link check failed for %s: %s", url, error)
        return CheckResult(
            Status.UNREACHABLE,
            "Nothing answered at that address.",
        )
    except Exception as error:  # noqa: BLE001 - never break the caller's request
        logger.warning("unexpected link-check failure for %s: %s", url, error)
        return CheckResult(Status.UNKNOWN, "That link could not be checked just now.")
    finally:
        _conn.create_connection = previous


def _interpret(code: int, body: str, final_url: str, content_type: str) -> CheckResult:
    if code in (401, 403):
        return CheckResult(
            Status.SIGN_IN_REQUIRED,
            "That link asks for a sign-in, so nobody but you can open it. Change "
            "its sharing setting to 'anyone with the link'.",
            code, final_url, content_type,
        )
    if code == 404 or code == 410:
        return CheckResult(
            Status.NOT_FOUND,
            "Nothing is there. The link may be mistyped, or the file may have "
            "been moved or deleted.",
            code, final_url, content_type,
        )
    if code == 429:
        return CheckResult(
            Status.UNKNOWN,
            "That site is rate-limiting us. Try checking again shortly.",
            code, final_url, content_type,
        )
    if code >= 500:
        return CheckResult(
            Status.UNREACHABLE,
            f"That site returned an error ({code}). It may be temporarily down.",
            code, final_url, content_type,
        )
    if code >= 400:
        return CheckResult(
            Status.UNREACHABLE,
            f"That link returned {code}.",
            code, final_url, content_type,
        )

    # 2xx/3xx. The status says yes; the body may still say no.
    if _looks_like_a_sign_in_wall(body, final_url):
        return CheckResult(
            Status.SIGN_IN_REQUIRED,
            "That link opens a sign-in or 'request access' page rather than the "
            "file itself. Change its sharing setting to 'anyone with the link'.",
            code, final_url, content_type,
        )
    return CheckResult(
        Status.OK,
        "Anyone with this link can open it.",
        code, final_url, content_type,
    )
