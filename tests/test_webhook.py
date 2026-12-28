"""Sending to a webhook: what is refused, and that a checked address is the one connected to.

Nothing here uses a network: name look-ups and connections are replaced."""

import json
import re
import socket
import ssl
import threading
import time
from types import SimpleNamespace

import pytest

from netmonlt import webhook
from netmonlt.webhook import AddressError, Target, WebhookError, is_public, parse_address, send

DISCORD = "https://discord.com/api/webhooks/123456789012345678/" + "aB3_-" * 13
TARGET = Target("hooks.example.com", "/x?k=SECRET")


@pytest.mark.parametrize("url", [DISCORD, DISCORD.replace("/api/", "/api/v10/"),
                                 DISCORD.replace("discord.com", "ptb.discord.com")])
def test_real_looking_discord_addresses_are_accepted(url):
    assert parse_address(url, "discord").path == url.split(".com", 1)[1]


@pytest.mark.parametrize("url", [
    "https://discord.com/", "https://discord.com.evil.example/api/webhooks/123456789/" + "a" * 60,
    "https://evil.example/api/webhooks/123456789012/" + "a" * 60, DISCORD + "/../../x",
    "https://discord.com/api/users/@me", "https://evil.example#" + DISCORD,
])
def test_only_discords_own_webhooks_count_as_discord(url):
    with pytest.raises(AddressError, match="not a Discord webhook"):
        parse_address(url, "discord")


@pytest.mark.parametrize("url, why", [
    ("http://hooks.example.com/x", "https://"), ("ftp://hooks.example.com/", "https://"),
    ("file:///etc/passwd", "https://"), ("hooks.example.com/x", "https://"),
    ("https://user:pw@hooks.example.com/", "user name"),
    ("https://@hooks.example.com/", "user name"),
    ("https://hooks.example.com:8443/", "port"), ("https://hooks.example.com:0/", "port"),
    ("https://hooks.example.com:99999/", "not a web address"),
    ("https://127.0.0.1/", "full name"), ("https://192.168.1.1/admin", "full name"),
    ("https://[::1]/", "full name"), ("https://2130706433/", "full name"),
    ("https://0x7f.1/", "full name"), ("https://0177.0.0.1/", "full name"),
    ("https://localhost/", "full name"), ("https://router/", "full name"),
    ("https:///x", "full name"), ("https://a..example/", "full name"),
    ("https://hooks.example.com/\r\nHost: evil", "not a web address"),
    ("https://hooks.example.com/ x", "not a web address"),
    ("https://hooks.example.com\\@evil.example/", "not a web address"),
    ("https://hooks.exämple.com/", "not a web address"),
    ("https://hooks.example.com/" + "a" * 1100, "not a web address"), ("", "https://"),
    (None, "not a web address"),
])
def test_other_addresses_are_refused_with_a_reason_that_does_not_repeat_them(url, why):
    with pytest.raises(AddressError, match=why) as caught:
        parse_address(url, "webhook")
    assert not url or url not in str(caught.value)


@pytest.mark.parametrize("address", """
    10.0.0.1 172.16.0.1 192.168.1.1 127.0.0.1 169.254.169.254 100.64.0.1 0.0.0.0 192.0.2.1
    198.18.0.1 224.0.0.1 255.255.255.255 ::1 :: fe80::1 fe80::1%eth0 fc00::1 ff02::1
    ::ffff:10.0.0.1 ::ffff:127.0.0.1 ::10.0.0.1 64:ff9b::a00:1 64:ff9b:1::a00:1 2002:a00:1::
    2001:0:4136:e378:8000:63bf:3fff:fdd2 fec0::1 fec0:0:0:ffff::1 5f00::1 4000::1 3fff::1
    2001:db8::1 192.88.99.1 not-an-address""".split())
def test_addresses_that_are_not_on_the_public_internet(address):
    assert not is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses(address):
    assert is_public(address)


def names(monkeypatch, *addresses):
    asked = []

    def look_up(host, port, **kw):
        asked.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    monkeypatch.setattr(socket, "getaddrinfo", look_up)
    return asked


@pytest.mark.parametrize("addresses", [("192.168.1.1",), ("8.8.8.8", "127.0.0.1"), ()])
def test_a_name_with_any_private_address_is_never_connected_to(monkeypatch, addresses):
    names(monkeypatch, *addresses)
    with pytest.raises(WebhookError, match="private network") as caught:
        send(TARGET, {}, post=lambda *a: pytest.fail("it connected"))
    assert not caught.value.retry


def test_it_connects_to_the_address_it_checked_without_looking_the_name_up_again(monkeypatch):
    """Otherwise a name could answer with a public address first and a private one second."""
    asked, connected = names(monkeypatch, "8.8.8.8", "8.8.4.4"), []

    def connect(address, timeout=None, **kw):
        connected.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(WebhookError, match="did not answer") as caught:
        send(TARGET, {})
    assert caught.value.retry
    assert connected == [("8.8.8.8", 443), ("8.8.4.4", 443)]
    assert asked == ["hooks.example.com"]


def test_a_name_that_does_not_exist_is_worth_trying_again(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    with pytest.raises(WebhookError, match="could not be found") as caught:
        send(TARGET, {})
    assert caught.value.retry


class FakeTls:
    """Stands in for the TLS layer: records the name checked, and returns the plain socket."""

    minimum_version = None

    def __init__(self):
        self.names = []

    def wrap_socket(self, plain, server_hostname):
        self.names.append(server_hostname)
        return plain


def serve(monkeypatch, answer: bytes, hold=None):
    """Make the 'connection' one end of a socket pair with a small server on the other."""
    ours, theirs = socket.socketpair()
    received, tls = [], FakeTls()

    def server():
        data = b""  # the head and the body may arrive separately: answer only once both have
        whole = re.compile(rb"Content-Length: (\d+)\r\n.*?\r\n\r\n(.*)", re.S)
        while not (match := whole.search(data)) or len(match[2]) < int(match[1]):
            data += theirs.recv(65536)
        received.append(data)
        theirs.sendall(answer)
        if hold is not None:
            hold.wait(5)
        theirs.close()

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: ours)
    monkeypatch.setattr(ssl, "create_default_context", lambda: tls)
    names(monkeypatch, "8.8.8.8")
    return received, tls, thread


def test_what_is_actually_sent(monkeypatch):
    received, tls, thread = serve(monkeypatch, b"HTTP/1.1 204 No Content\r\n\r\n")
    monkeypatch.setenv("HTTPS_PROXY", "http://192.168.1.1:3128")  # must make no difference
    send(TARGET, {"text": "hello"})
    thread.join(2)
    head, body = received[0].split(b"\r\n\r\n", 1)
    assert head.startswith(b"POST /x?k=SECRET HTTP/1.1\r\nHost: hooks.example.com\r\n")
    assert b"User-Agent: NetMonLT\r\n" in head + b"\r\n"
    assert json.loads(body) == {"text": "hello"}
    assert tls.names == ["hooks.example.com"]  # the certificate is checked against the name
    assert tls.minimum_version == ssl.TLSVersion.TLSv1_2


def test_a_service_that_drips_its_answer_is_cut_off(monkeypatch):
    monkeypatch.setattr(webhook, "TOTAL_TIMEOUT_S", 0.3)
    hold = threading.Event()
    _, _, thread = serve(monkeypatch, b"HTTP/1.", hold)
    with pytest.raises(WebhookError, match="did not answer"):
        send(TARGET, {})
    hold.set()
    thread.join(2)


def test_connecting_counts_towards_the_time_limit(monkeypatch):
    """Three addresses that never answer must not take three times as long."""
    allowed = []  # how long each attempt may take: all of it passes, on a stand-in clock
    monkeypatch.setattr(webhook, "time", SimpleNamespace(monotonic=lambda: 1000.0 + sum(allowed)))

    def never_answers(address, timeout):
        allowed.append(timeout)
        raise TimeoutError

    monkeypatch.setattr(socket, "create_connection", never_answers)
    names(monkeypatch, "8.8.8.8", "8.8.4.4", "1.1.1.1")
    with pytest.raises(WebhookError, match="did not answer"):
        send(TARGET, {})
    assert allowed == [5.0, 5.0]  # and no time is left for the third


@pytest.mark.parametrize("status, header, retry, after, words", [
    (429, "7", True, 7.0, "fewer"), (429, "soon", True, None, "fewer"),
    (429, None, True, None, "fewer"),
    (500, None, True, None, "code 500"), (503, None, True, None, "code 503"),
    (301, None, False, None, "redirect"), (307, None, False, None, "redirect"),
    (404, None, False, None, "new webhook"), (400, None, False, None, "refused"),
])
def test_what_each_answer_means(status, header, retry, after, words):
    calls = []

    def post(*args):
        calls.append(args)
        return status, header

    with pytest.raises(WebhookError, match=words) as caught:
        send(TARGET, {}, resolve=lambda host: ["8.8.8.8"], post=post)
    assert (caught.value.retry, caught.value.after_s) == (retry, after)
    assert len(calls) == 1  # a redirect is not followed


def test_no_error_or_representation_contains_the_address():
    def fail(*args):
        raise OSError("connecting to hooks.example.com/x?k=SECRET failed")

    with pytest.raises(WebhookError) as caught:
        send(TARGET, {}, resolve=lambda host: ["8.8.8.8"], post=fail)
    assert "SECRET" not in str(caught.value) and caught.value.__suppress_context__
    assert "SECRET" not in repr(TARGET) and "example" not in repr(TARGET)


def test_a_hostile_address_is_refused_quickly():
    """Patterns can be made to take very long by the right text, so the length is limited first."""
    started = time.perf_counter()
    for piece in ("0.", "a-.", "a", "a.", "-"):
        with pytest.raises(AddressError):
            parse_address("https://" + piece * 500_000, "webhook")
        with pytest.raises(AddressError):
            parse_address("https://" + (piece * 1024)[:1000] + "!", "webhook")
    assert time.perf_counter() - started < 1
