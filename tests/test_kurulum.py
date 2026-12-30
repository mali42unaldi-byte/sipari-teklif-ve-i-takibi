"""Gerçek süreçlerle uçtan uca: kurulum, çift açılış, güncelleme, geri alma, durdurma."""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

DEPO = Path(__file__).resolve().parent.parent


def bekle(kosul, sure=60):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.3)
    return False


@pytest.fixture
def kurulum(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    yayin = tmp_path / "yayin"
    yayin.mkdir()
    shutil.copy(DEPO / "VERSION", yayin / "VERSION")

    class Sunucu(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(yayin))

        def log_message(self, *a):
            pass

    h = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sunucu)
    threading.Thread(target=h.serve_forever, daemon=True).start()
    ortam = {k: v for k, v in os.environ.items() if k != "ISTAKIP_VERI"}
    ortam.update(ISTAKIP_GUNCELLEME_URL=f"http://127.0.0.1:{h.server_port}", PYTHONUTF8="1", no_proxy="*")
    hedef = tmp_path / "Kurulum Ünaldı"  # boşluk ve Türkçe karakterli yol
    if os.name == "nt":  # kısayollar gerçek masaüstüne yazılmasın diye bu test yalnızca başlatıcıyı dener
        pytest.skip("Windows'ta KUR.bat iş akışıyla sınanır")
    r = subprocess.run([sys.executable, DEPO / "kur.py", "--hedef", hedef, "--sessiz", "--port", str(port)],
                       env=ortam, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr

    class K:
        pass
    k = K()
    k.hedef, k.yayin, k.port = hedef, yayin, port

    def surum():
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    f"http://127.0.0.1:{port}/saglik", timeout=2) as y:
                return json.load(y)["surum"]
        except OSError:
            return None

    def komut(*a):
        return subprocess.run([sys.executable, hedef / "uygulama" / "yonet.py", *a], env=ortam,
                              capture_output=True, text=True, timeout=60)

    def yayinla(s, boz=False):
        (yayin / "VERSION").write_text(s)
        with zipfile.ZipFile(yayin / "zip", "w") as z:
            for ad in subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard"], cwd=DEPO,
                                              text=True).split("\n"):
                if not ad or not (DEPO / ad).exists():
                    continue
                veri = (DEPO / ad).read_bytes()
                if ad == "VERSION":
                    veri = s.encode()
                if ad == "istakip/sunucu.py" and boz:
                    veri = b"raise SystemExit('bozuk surum')\n"
                z.writestr(f"depo-abc/{ad}", veri)
    k.surum, k.komut, k.yayinla, k.ortam = surum, komut, yayinla, ortam
    yield k
    komut("durdur")
    h.shutdown()


def test_yasam_dongusu(kurulum):
    k = kurulum
    ilk = (DEPO / "VERSION").read_text().strip()
    assert k.surum() == ilk
    assert (k.hedef / "BASLAT.bat").exists()
    # ikinci açılış yeni süreç başlatmadan çıkar
    assert subprocess.run([sys.executable, k.hedef / "uygulama" / "baslatici.py"], env=k.ortam,
                          timeout=30).returncode == 0
    assert "güncel" in k.komut("guncelle").stdout
    (k.hedef / "veri" / "benim.txt").write_text("dokunma")

    k.yayinla("90.0.0")
    (k.yayin / "VERSION").write_text("89.0.0")  # önbellekteki eski numara, zip daha yeni
    r = k.komut("guncelle")
    assert r.returncode == 0, r.stdout + r.stderr
    assert k.surum() == "90.0.0"
    assert (k.hedef / "veri" / "yedek" / "guncelleme-oncesi.db").exists()

    k.yayinla("91.0.0", boz=True)
    r = k.komut("guncelle")
    assert r.returncode == 1 and "önceki sürüme dönüldü" in r.stdout
    assert bekle(lambda: k.surum() == "90.0.0")
    # sunucunun açılıştaki kontrolü "hata"yı siler, geri dönüş bilgisi yine de kalmalı
    durum = lambda: json.loads((k.hedef / "veri" / "guncelleme.json").read_text(encoding="utf-8"))
    assert bekle(lambda: not durum()["hata"], 15)
    assert durum()["atla"] == "91.0.0"
    assert (k.hedef / "veri" / "benim.txt").read_text() == "dokunma"

    assert k.komut("durdur").returncode == 0
    assert k.surum() is None
