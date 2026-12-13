"""All network operations intercepted. The two URLs are synthetic."""
import ssl

import httpx
import pytest

from app.dual_entry import PreferredEntry, send_chat


@pytest.fixture
def routes():
    seen, bad, statuses = [], {}, {}

    def handle(request):
        port = request.url.port
        seen.append(port)
        if port in bad:
            raise bad[port]
        return httpx.Response(statuses.get(port, 200), headers={"Location": "https://wrong.invalid"})

    with (httpx.Client(base_url="https://portal.invalid", transport=httpx.MockTransport(handle)) as a,
          httpx.Client(base_url="https://portal.invalid:8443", transport=httpx.MockTransport(handle)) as b):
        yield a,b,seen,bad,statuses


def test_switch_temporarily_routes_new_requests_to_reachable_entry(routes):
    a,b,seen,bad,statuses=routes
    now=[0]
    route=PreferredEntry(a,b,clock=lambda:now[0])
    bad[None]=httpx.ConnectTimeout("test-only connect")
    deliver=lambda: route.chat(team_key="demo",prompt="test")
    assert deliver().attempts==(1,2)
    del bad[None]
    now[0]=59
    assert deliver().attempts==(2,)
    now[0]=60
    assert deliver().attempts==(1,)
    assert seen==[None,8443,8443,None]


def test_first_entry_still_unavailable_at_preference_expiry(routes):
    a, b, seen, bad, _ = routes
    now = [0]
    route = PreferredEntry(a, b, clock=lambda: now[0])
    bad[None] = httpx.ConnectTimeout("synthetic first entry still offline")
    for at, attempts in ((0, (1, 2)), (59, (2,)), (60, (1, 2)), (61, (2,)), (120, (1, 2))):
        now[0] = at
        assert route.chat(team_key="demo", prompt="test").attempts == attempts
    assert seen == [None, 8443, 8443, None, 8443, 8443, None, 8443]


def test_second_can_recover_to_first_before_timer(routes):
    a,b,seen,bad,statuses=routes
    route=PreferredEntry(a,b)
    bad[None]=httpx.ConnectError("first")
    assert route.chat(team_key="demo",prompt="one").entry==2
    del bad[None]
    bad[8443]=httpx.ConnectError("second")
    assert route.chat(team_key="demo",prompt="two").attempts==(2,1)
    assert route.chat(team_key="demo",prompt="three").attempts==(1,)


def test_http_errors_and_redirects_are_not_replayed(routes):
    a,b,seen,bad,statuses=routes
    for code in (301,307,401,422,429,502,503):
        statuses[None]=code
        result=send_chat(a,b,team_key="demo",prompt="test")
        assert result.response.status_code==code and result.attempts==(1,)
    assert seen==[None]*7


def test_refuse_cross_host_and_cleartext(routes):
    a,b,seen,bad,statuses=routes
    for url in ("https://other.invalid:8443","http://portal.invalid:8443","https://portal.invalid"):
        with httpx.Client(base_url=url,trust_env=False) as other:
            with pytest.raises(ValueError):
                send_chat(a,other,team_key="demo",prompt="test")
    assert seen==[]


def test_no_retry_when_delivery_or_certificate_is_uncertain(routes):
    a,b,seen,bad,statuses=routes
    cert=httpx.ConnectError("TLS")
    cert.__cause__=ssl.SSLCertVerificationError("demonstration")
    for e in (httpx.ReadTimeout("read"),httpx.WriteTimeout("write"),cert):
        bad[None]=e
        with pytest.raises(type(e)):
            send_chat(a,b,team_key="demo",prompt="test")
    assert seen==[None]*3
