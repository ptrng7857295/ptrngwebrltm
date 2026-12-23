import requests
import json
import time
from datetime import datetime, timezone, timedelta

WIB = timezone(timedelta(hours=7))

from config import (
    EXCHANGE_API_URL,
    ANTAM_JUAL_MARKUP, ANTAM_BUYBACK_MARKUP
)

TROY_OZ_TO_GRAM    = 31.1035
JAM_ACUAN          = 4     # Jam acuan baseline (WIB)
MENIT_ACUAN        = 15    # Menit acuan baseline
JAM_GANTI_ACUAN    = 8     # Acuan berganti tanggal saat melewati jam ini
MENIT_GANTI_ACUAN  = 55    # Menit ganti acuan

# ─── SUMBER DATA: xaus.com (gratis, tanpa API key) ─────────────
XAUS_SPOT_URL            = "https://xaus.com/api/v1/spot"
XAUS_INTRADAY_URL        = "https://xaus.com/api/v1/intraday"
TOLERANSI_BASELINE_MENIT = 30    # titik baseline lebih jauh dari ini = ada gap data (hanya peringatan)
MAKS_UMUR_STALE_DETIK    = 900   # harga stale lebih tua dari 15 menit tidak dipakai


def _get_json(url: str, params: dict, percobaan: int = 3):
    """
    GET JSON dengan retry.
    Jawaban 429 dari xaus.com datang tanpa body: tunggu 60 detik sekali,
    kalau masih 429 menyerah (supaya tidak melewati timeout workflow).
    """
    sudah_429 = False
    for i in range(percobaan):
        try:
            res = requests.get(url, params=params, timeout=15)
            if res.status_code == 429:
                if sudah_429:
                    print(f"[fetch] {url} masih kena rate limit (429), menyerah")
                    return None
                sudah_429 = True
                print(f"[fetch] {url} kena rate limit (429), tunggu 60 detik...")
                time.sleep(60)
                continue
            res.raise_for_status()
            return res.json()
        except Exception as e:
            print(f"[fetch] Percobaan {i+1} gagal ({url}): {e}")
            time.sleep(5)
    return None


def fetch_xauusd() -> tuple[float, float, str]:
    """
    Ambil harga XAU/USD spot dari xaus.com (tanpa API key).

    Harga sekarang : /api/v1/spot -> spot_usd_oz (harga spot asli, bukan futures)
    Baseline       : /api/v1/intraday (rekaman tiap 5 menit, maks 48 jam ke belakang)
                     titik terdekat ke JAM_ACUAN:MENIT_ACUAN WIB.

    Logika tanggal baseline:
    - Sudah lewat JAM_GANTI_ACUAN:MENIT_GANTI_ACUAN WIB -> baseline HARI INI
    - Belum lewat                                        -> baseline KEMARIN

    Contoh (JAM_ACUAN 04:15, ganti 08:55):
    - 17 Jul 07:21 -> baseline 16 Jul 04:15
    - 17 Jul 11:00 -> baseline 17 Jul 04:15
    - 18 Jul 03:00 -> baseline 17 Jul 04:15
    - 18 Jul 09:00 -> baseline 18 Jul 04:15

    Jika gagal total: return (0.0, 0.0) sehingga main.py skip cycle ini
    dan data.json tetap berisi data terakhir yang valid.

    Returns: (harga_sekarang, harga_acuan, waktu_acuan_iso)
    waktu_acuan_iso = jam titik rekaman yang benar-benar dipakai sebagai acuan
    (format ISO 8601 WIB, mis. 2026-12-07T04:15+07:00), atau "" jika tidak ada.
    """
    try:
        # ── Harga sekarang ────────────────────────────────────
        spot = _get_json(XAUS_SPOT_URL, {"compact": "1"})
        if not spot:
            raise Exception("spot tidak bisa diambil dari xaus.com")

        state  = spot.get("data_state") or {}
        status = state.get("status")
        if status == "unavailable":
            raise Exception("xaus.com: harga tidak tersedia (unavailable)")
        if status == "stale" and (state.get("age_seconds") or 0) > MAKS_UMUR_STALE_DETIK:
            raise Exception(f"xaus.com: harga stale, umur {state.get('age_seconds')} detik")

        price = float(spot["spot_usd_oz"])

        # ── Tanggal baseline ──────────────────────────────────
        now_wib = datetime.now(WIB)

        waktu_ganti_menit    = JAM_GANTI_ACUAN * 60 + MENIT_GANTI_ACUAN
        waktu_sekarang_menit = now_wib.hour * 60 + now_wib.minute

        if waktu_sekarang_menit >= waktu_ganti_menit:
            tanggal_acuan = now_wib.date()
        else:
            tanggal_acuan = (now_wib - timedelta(days=1)).date()

        target_dt = datetime(tanggal_acuan.year, tanggal_acuan.month, tanggal_acuan.day,
                             JAM_ACUAN, MENIT_ACUAN, tzinfo=WIB)
        target_ts = target_dt.timestamp()

        # ── Harga baseline: titik rekaman terdekat ────────────
        intraday = _get_json(XAUS_INTRADAY_URL, {"symbol": "xau", "hours": 48})
        points   = (intraday or {}).get("points") or []

        if points:
            terdekat       = min(points, key=lambda p: abs(p["t"] - target_ts))
            prev_close     = float(terdekat["p"])
            selisih_menit  = abs(terdekat["t"] - target_ts) / 60
            waktu_baseline = datetime.fromtimestamp(terdekat["t"], WIB).strftime("%Y-%m-%d %H:%M")
            waktu_baseline_iso = datetime.fromtimestamp(terdekat["t"], WIB).isoformat(timespec="minutes")
            ket_baseline   = (f"{waktu_baseline} WIB (target {tanggal_acuan} "
                              f"{JAM_ACUAN:02d}:{MENIT_ACUAN:02d}, selisih {selisih_menit:.0f} menit)")
            if selisih_menit > TOLERANSI_BASELINE_MENIT:
                print(f"[fetch] PERINGATAN: titik baseline terdekat berjarak {selisih_menit:.0f} menit dari target (ada gap data)")
        else:
            prev_close     = price
            waktu_baseline_iso = ""
            ket_baseline   = "TIDAK ADA DATA, baseline = harga sekarang (change = 0)"
            print("[fetch] PERINGATAN: data intraday kosong, baseline = harga sekarang")

        print(f"[fetch] XAUUSD       : ${price:,.2f} (status {status})")
        print(f"[fetch] Baseline dari : {ket_baseline}")
        print(f"[fetch] Harga baseline: ${prev_close:,.2f}")
        return price, prev_close, waktu_baseline_iso
    except Exception as e:
        print(f"[fetch] ERROR ambil XAUUSD: {e}")
        return 0.0, 0.0, ""


def fetch_usd_idr() -> float:
    """Ambil kurs USD/IDR dari ExchangeRate API"""
    try:
        res = requests.get(EXCHANGE_API_URL, timeout=10)
        res.raise_for_status()
        data = res.json()
        rate = data.get("conversion_rate", 0)
        print(f"[fetch] USD/IDR: Rp {rate:,.0f}")
        return float(rate)
    except Exception as e:
        print(f"[fetch] ERROR ambil kurs: {e}")
        return 0.0


def get_price_data() -> dict:
    """
    Hitung semua data harga yang diperlukan untuk generate gambar.

    Returns dict berisi:
    - xauusd_oz      : harga XAU per troy ounce (USD)
    - xauusd_gram    : harga XAU per gram (USD)
    - usd_idr        : kurs USD ke IDR
    - idr_per_gram   : harga emas per gram (IDR)
    - antam_jual     : estimasi harga jual Antam per gram (IDR)
    - antam_buyback  : estimasi harga buyback Antam per gram (IDR)
    - change_pct     : perubahan harga (%) vs prev close
    - change_idr     : selisih harga IDR per gram vs kemarin
    - timestamp      : waktu fetch (WIB)
    - waktu_iso, baseline_oz, baseline_idr_per_gram, baseline_waktu_iso : dipakai history.json
    """

    xauusd_oz, prev_close, baseline_waktu_iso = fetch_xauusd()
    usd_idr                                   = fetch_usd_idr()

    xauusd_gram  = xauusd_oz / TROY_OZ_TO_GRAM if xauusd_oz else 0
    idr_per_gram = xauusd_gram * usd_idr

    antam_jual    = idr_per_gram * ANTAM_JUAL_MARKUP
    antam_buyback = idr_per_gram * ANTAM_BUYBACK_MARKUP

    # Harga acuan (baseline) dalam Rupiah per gram, pakai kurs yang sama dengan harga sekarang
    # sehingga: idr_per_gram - baseline_idr_per_gram = change_idr
    baseline_idr_per_gram = (prev_close / TROY_OZ_TO_GRAM) * usd_idr if prev_close else 0

    # Hitung perubahan vs prev close
    if prev_close and prev_close > 0:
        change_oz  = xauusd_oz - prev_close
        change_pct = (change_oz / prev_close) * 100
        change_idr = (change_oz / TROY_OZ_TO_GRAM) * usd_idr
    else:
        change_pct = 0.0
        change_idr = 0.0

    now_wib = datetime.now(WIB)

    data = {
        "xauusd_oz"     : xauusd_oz,
        "xauusd_gram"   : xauusd_gram,
        "usd_idr"       : usd_idr,
        "idr_per_gram"  : idr_per_gram,
        "antam_jual"    : antam_jual,
        "antam_buyback" : antam_buyback,
        "change_pct"    : change_pct,
        "change_idr"    : change_idr,
        "timestamp"     : now_wib.strftime("%d %b %Y %H:%M WIB"),
        # ── untuk history.json ───────────────────────────────
        "waktu_iso"             : now_wib.isoformat(timespec="seconds"),
        "baseline_oz"           : prev_close,
        "baseline_idr_per_gram" : baseline_idr_per_gram,
        "baseline_waktu_iso"    : baseline_waktu_iso,
    }

    print(f"\n[fetch] ── RINGKASAN ──────────────────────")
    print(f"  XAUUSD/oz   : ${xauusd_oz:,.2f}")
    print(f"  Prev Close  : ${prev_close:,.2f}")
    print(f"  XAUUSD/gram : ${xauusd_gram:,.4f}")
    print(f"  USD/IDR     : Rp {usd_idr:,.0f}")
    print(f"  IDR/gram    : Rp {idr_per_gram:,.0f}")
    print(f"  Antam Jual  : Rp {antam_jual:,.0f}")
    print(f"  Antam BB    : Rp {antam_buyback:,.0f}")
    print(f"  Change      : {change_pct:+.2f}% | IDR {change_idr:+,.0f}/gr")
    print(f"  Waktu       : {data['timestamp']}")
    print(f"────────────────────────────────────────\n")

    return data


if __name__ == "__main__":
    result = get_price_data()
    print(json.dumps(result, indent=2, default=str))
