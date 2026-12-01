import asyncio
import json
import socket
import stat

from server.network import DISCOVERY_PORT, Tunnel, start_discovery


def test_discovery_replies():
    async def run():
        transport = await start_discovery(8123)
        assert transport is not None
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        sock.sendto(b"PCMM_DISCOVER", ("127.0.0.1", DISCOVERY_PORT))
        loop = asyncio.get_running_loop()
        data = await asyncio.wait_for(loop.sock_recv(sock, 1024), 3)
        transport.close()
        sock.close()
        return json.loads(data)

    reply = asyncio.run(run())
    assert reply["pcmm"] == 1 and reply["port"] == 8123


def test_tunnel_reports_url(tmp_path):
    fake = tmp_path / "cloudflared"
    fake.write_text("#!/bin/sh\necho 'INF |  https://abc-def-123.trycloudflare.com  |' >&2\nsleep 30\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    urls = []

    async def run():
        got = asyncio.Event()

        async def on_url(url):
            urls.append(url)
            got.set()

        t = Tunnel(fake, 8000, on_url)
        t.start()
        await asyncio.wait_for(got.wait(), 5)
        got.clear()
        t.stop()
        await asyncio.wait_for(got.wait(), 5)
        # hidupkan semula serta-merta (thread lama mungkin masih berhenti)
        got.clear()
        t.start()
        await asyncio.wait_for(got.wait(), 5)
        assert t.running
        t.stop()

    asyncio.run(run())
    assert urls[:3] == ["https://abc-def-123.trycloudflare.com", None, "https://abc-def-123.trycloudflare.com"]
