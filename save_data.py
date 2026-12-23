import json
import os

DATA_JSON_PATH    = "data.json"
HISTORY_JSON_PATH = "history.json"

# ─── PENGATURAN HISTORY ────────────────────────────────────
# Jumlah data terakhir yang disimpan di history.json — UBAH DI SINI.
# Update tiap 10 menit, jadi 20 data = riwayat sekitar 3 jam 20 menit.
MAKS_HISTORY = 10000


def save_data_json(data: dict) -> None:
    """
    Simpan data harga ke file data.json di root repo.
    File ini di-fetch oleh halaman web via GitHub raw URL.
    Setelah itu, data yang sama ditambahkan juga ke history.json.
    """
    output = {
        "xauusd_oz"     : round(data.get("xauusd_oz", 0), 2),
        "idr_per_gram"  : round(data.get("idr_per_gram", 0)),
        "antam_jual"    : round(data.get("antam_jual", 0)),
        "antam_buyback" : round(data.get("antam_buyback", 0)),
        "change_pct"    : round(data.get("change_pct", 0), 2),
        "change_idr"    : round(data.get("change_idr", 0)),
        "usd_idr"       : round(data.get("usd_idr", 0)),
        "timestamp"     : data.get("timestamp", "")
    }

    with open(DATA_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"[save] data.json disimpan: {output}")

    # History ditambah SETELAH data.json aman tersimpan.
    # Kegagalan history tidak boleh menggagalkan data.json.
    try:
        save_history_json(data)
    except Exception as e:
        print(f"[save] ⚠️  Gagal update history.json: {e}")


def _baca_history() -> list:
    """Baca daftar data lama dari history.json. File belum ada / rusak -> daftar kosong."""
    if not os.path.exists(HISTORY_JSON_PATH):
        return []

    try:
        with open(HISTORY_JSON_PATH, "r", encoding="utf-8") as f:
            isi = json.load(f)
    except (OSError, ValueError):
        print("[save] ⚠️  history.json tidak terbaca/rusak, mulai dari daftar kosong")
        return []

    daftar = isi.get("data") if isinstance(isi, dict) else isi
    return daftar if isinstance(daftar, list) else []


def save_history_json(data: dict) -> None:
    """
    Tambahkan data terbaru ke history.json (urutan: TERBARU di paling atas).
    Hanya MAKS_HISTORY data terakhir yang disimpan, sisanya dibuang.

    Tiap baris menyimpan acuan (baseline)-nya sendiri, karena acuan bisa berganti
    di tengah riwayat (mis. pukul 08:55).
    """
    record = {
        "waktu"                 : data.get("waktu_iso", ""),
        "xauusd_oz"             : round(data.get("xauusd_oz", 0), 2),
        "usd_idr"               : round(data.get("usd_idr", 0)),
        "idr_per_gram"          : round(data.get("idr_per_gram", 0)),
        "change_idr"            : round(data.get("change_idr", 0)),
        "change_pct"            : round(data.get("change_pct", 0), 2),
        "baseline_oz"           : round(data.get("baseline_oz", 0), 2),
        "baseline_idr_per_gram" : round(data.get("baseline_idr_per_gram", 0)),
        "baseline_waktu"        : data.get("baseline_waktu_iso", ""),
    }

    batas  = max(1, int(MAKS_HISTORY))
    daftar = [record] + _baca_history()
    daftar = daftar[:batas]

    isi = {
        "maks_data" : batas,
        "data"      : daftar,
    }

    # Tulis ke file sementara lalu ganti, supaya history.json tidak pernah setengah tertulis
    sementara = HISTORY_JSON_PATH + ".tmp"
    with open(sementara, "w", encoding="utf-8") as f:
        json.dump(isi, f, indent=2, ensure_ascii=False)
    os.replace(sementara, HISTORY_JSON_PATH)

    print(f"[save] history.json diupdate: {len(daftar)} dari maks {batas} data")
