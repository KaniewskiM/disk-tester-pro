"""
Testy jednostkowe i integracyjne dla Disk Tester Pro.
Weryfikuje poprawność algorytmów wykrywania fałszywych pojemności,
obliczeń prędkości, formatowania jednostek oraz generowania raportów.
"""

import os
import shutil
import tempfile
import numpy as np
from disk_info import format_bytes, get_target_full_info
from tester import (
    DiskTesterEngine,
    generate_pattern_block,
    analyze_corruption_pattern,
    MAGIC_SALT
)
from reporter import DiskReporter
from disk_tester import parse_size_string


def make_test_temp_dir(prefix: str) -> str:
    """Tworzy katalog roboczy testu w .test_artifacts obok tego pliku."""
    artifacts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".test_artifacts")
    os.makedirs(artifacts_dir, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=artifacts_dir)


def test_format_bytes():
    assert format_bytes(0) == "0.00 B"
    assert format_bytes(1024) == "1.00 KB"
    assert format_bytes(1024 * 1024) == "1.00 MB"
    assert format_bytes(1024 * 1024 * 1024) == "1.00 GB"
    print("[PASS] test_format_bytes")


def test_parse_size_string():
    free = 100 * 1024 * 1024 * 1024  # 100 GB
    assert parse_size_string("500MB", free) == 500 * 1024 * 1024
    assert parse_size_string("8GB", free) == 8 * 1024 * 1024 * 1024
    assert parse_size_string("full", free) == free - (50 * 1024 * 1024)
    print("[PASS] test_parse_size_string")


def test_engine_normal_write_and_verify():
    """Testuje pełną ścieżkę zapisu i weryfikacji na małym tymczasowym katalogu (16 MB)."""
    temp_dir = make_test_temp_dir("disk_test_unit_")
    try:
        test_size = 16 * 1024 * 1024  # 16 MB
        engine = DiskTesterEngine(
            target_path=temp_dir,
            total_test_bytes=test_size,
            chunk_size=8 * 1024 * 1024,
            block_size=2 * 1024 * 1024,
            keep_test_files=False
        )
        
        ok_w = engine.run_write_phase()
        assert ok_w, "Faza zapisu nie powiodła się"
        assert engine.bytes_written == test_size
        assert engine.write_tracker.avg_speed > 0
        
        ok_r = engine.run_verify_phase()
        assert ok_r, "Faza weryfikacji nie powiodła się"
        assert engine.bytes_verified_ok == test_size
        assert engine.bytes_corrupted == 0
        
        summary = engine.get_summary_report()
        assert summary['verdict'] == "OK"
        print(f"[PASS] test_engine_normal_write_and_verify (Speed W: {summary['write_stats']['avg_speed_mbs']:.1f} MB/s, R: {summary['read_stats']['avg_speed_mbs']:.1f} MB/s)")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_engine_fake_drive_simulation():
    """Symuluje fałszywy dysk (kontroler zapętla zapis po 4 MB)."""
    temp_dir = make_test_temp_dir("disk_test_fake_")
    try:
        test_size = 12 * 1024 * 1024  # 12 MB
        engine = DiskTesterEngine(
            target_path=temp_dir,
            total_test_bytes=test_size,
            chunk_size=4 * 1024 * 1024,
            block_size=1 * 1024 * 1024,
            keep_test_files=True
        )
        
        engine.run_write_phase()
        
        # Celowo nadpisujemy drugi plik zawartością pierwszego (typowe zapętlenie LBA fake pendrive)
        files = sorted([os.path.join(engine.test_dir, f) for f in os.listdir(engine.test_dir) if f.endswith('.dat')])
        if len(files) >= 2:
            shutil.copyfile(files[0], files[1])
            
        engine.run_verify_phase()
        summary = engine.get_summary_report()
        
        assert summary['is_fake'] == True, "Powinien zostać wykryty fałszywy dysk (fake drive)"
        assert summary['bytes_corrupted'] > 0
        print(f"[PASS] test_engine_fake_drive_simulation -> Wykryto: {summary['verdict_pl']}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_reporter_export():
    """Testuje generowanie i zapis raportu."""
    temp_dir = make_test_temp_dir("disk_test_report_")
    try:
        reporter = DiskReporter()
        dummy_drive = {
            'target_path': 'C:\\Test',
            'hardware': {'model': 'Test SSD 1TB', 'interface_type': 'NVMe'},
            'usage': {'total_str': '1.00 TB', 'free_str': '500.00 GB', 'total_bytes': 1000000000000, 'free_bytes': 500000000000},
            'volume_info': {'fs_type': 'NTFS', 'volume_name': 'System'},
            'cluster_info': {'cluster_size_str': '4.00 KB', 'bytes_per_sector': 512}
        }
        dummy_summary = {
            'verdict': 'OK',
            'verdict_pl': 'DYSK SPRAWNY',
            'bytes_written': 1024 * 1024 * 100,
            'bytes_verified_ok': 1024 * 1024 * 100,
            'bytes_corrupted': 0,
            'detected_real_capacity_bytes': 1024 * 1024 * 100,
            'write_stats': {'total_bytes': 1024*1024*100, 'elapsed_seconds': 1.0, 'avg_speed_mbs': 100.0, 'min_speed_mbs': 95.0, 'max_speed_mbs': 105.0},
            'read_stats': {'total_bytes': 1024*1024*100, 'elapsed_seconds': 0.5, 'avg_speed_mbs': 200.0, 'min_speed_mbs': 190.0, 'max_speed_mbs': 210.0}
        }
        txt_path, json_path = reporter.save_reports(temp_dir, dummy_drive, dummy_summary)
        assert os.path.exists(txt_path)
        assert os.path.exists(json_path)
        print(f"[PASS] test_reporter_export -> Zapisano {os.path.basename(txt_path)} oraz {os.path.basename(json_path)}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == '__main__':
    print("=== Uruchamianie testów sprawdzających Disk Tester Pro ===")
    test_format_bytes()
    test_parse_size_string()
    test_engine_normal_write_and_verify()
    test_engine_fake_drive_simulation()
    test_reporter_export()
    print("=== Wszystkie testy zaliczone sukcesem! ===")
