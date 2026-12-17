"""
Silnik testowania rzeczywistej pojemności, integralności danych
oraz wydajności przesyłu (Write/Read speed) dla dysków i pamięci flash.
"""

import os
import sys
import time
import math
import shutil
import zlib
from typing import Dict, List, Optional, Callable, Any, Tuple
import numpy as np

# Stała maskująca dla wzorca (zapobiega kompresji w locie w tanich kontrolerach)
MAGIC_SALT = np.uint32(0x5A5AA5A5)
DEFAULT_BLOCK_SIZE = 4 * 1024 * 1024  # 4 MB na pojedynczy blok I/O
DEFAULT_CHUNK_SIZE = 1024 * 1024 * 1024  # 1 GB na pojedynczy plik testowy (.dat)


class SpeedTracker:
    """Klasa do precyzyjnego śledzenia prędkości transferu (chwilowej, średniej, min, max)."""
    def __init__(self):
        self.start_time: float = 0.0
        self.last_sample_time: float = 0.0
        self.last_sample_bytes: int = 0
        self.total_bytes: int = 0
        self.instant_speed: float = 0.0  # B/s
        self.avg_speed: float = 0.0      # B/s
        self.min_speed: float = float('inf')
        self.max_speed: float = 0.0
        self.speed_samples: List[float] = []

    def start(self):
        self.start_time = time.perf_counter()
        self.last_sample_time = self.start_time
        self.last_sample_bytes = 0
        self.total_bytes = 0
        self.instant_speed = 0.0
        self.avg_speed = 0.0
        self.min_speed = float('inf')
        self.max_speed = 0.0
        self.speed_samples.clear()

    def update(self, current_total_bytes: int):
        now = time.perf_counter()
        self.total_bytes = current_total_bytes
        elapsed_total = now - self.start_time
        
        if elapsed_total > 0:
            self.avg_speed = self.total_bytes / elapsed_total
            
        # Próbkowanie prędkości chwilowej (co min. 0.3s)
        sample_elapsed = now - self.last_sample_time
        if sample_elapsed >= 0.3:
            bytes_delta = current_total_bytes - self.last_sample_bytes
            self.instant_speed = bytes_delta / sample_elapsed
            self.last_sample_time = now
            self.last_sample_bytes = current_total_bytes
            
            # Rejestruj min/max (pomijając pierwsze 0.5s rozruchu)
            if elapsed_total > 0.5:
                speed_mb = self.instant_speed / (1024 * 1024)
                self.speed_samples.append(speed_mb)
                if speed_mb > self.max_speed:
                    self.max_speed = speed_mb
                if speed_mb < self.min_speed:
                    self.min_speed = speed_mb

    def finish(self):
        now = time.perf_counter()
        elapsed_total = now - self.start_time
        if elapsed_total > 0:
            self.avg_speed = self.total_bytes / elapsed_total
        if self.min_speed == float('inf'):
            self.min_speed = self.avg_speed / (1024 * 1024)
        if self.max_speed == 0.0:
            self.max_speed = self.avg_speed / (1024 * 1024)

    def get_stats(self) -> Dict[str, Any]:
        elapsed = time.perf_counter() - self.start_time if self.start_time > 0 else 0
        return {
            'total_bytes': self.total_bytes,
            'elapsed_seconds': elapsed,
            'avg_speed_mbs': self.avg_speed / (1024 * 1024),
            'min_speed_mbs': self.min_speed if self.min_speed != float('inf') else 0.0,
            'max_speed_mbs': self.max_speed,
            'instant_speed_mbs': self.instant_speed / (1024 * 1024)
        }


def generate_pattern_block(global_byte_offset: int, size_bytes: int) -> bytes:
    """
    Generuje pseudolosowy blok danych powiązany ściśle z pozycją global_byte_offset.
    Wszystkie słowa 4-bajtowe (uint32) są unikalne w całym teście dysku.
    """
    num_elements = size_bytes // 4
    start_index = global_byte_offset // 4
    # Generowanie sekwencji z maskowaniem XOR
    arr = np.arange(start_index, start_index + num_elements, dtype=np.uint32) ^ MAGIC_SALT
    return arr.tobytes()


def analyze_corruption_pattern(read_bytes: bytes, global_byte_offset: int, size_bytes: int) -> Dict[str, Any]:
    """
    Analizuje uszkodzony blok danych w celu wykrycia:
    1. Czy kontroler dysku się zapętlił (fake drive / wrap-around).
    2. Czy odczytano same zera / uszkodzone komórki (bad sectors).
    """
    num_elements = size_bytes // 4
    expected_start = global_byte_offset // 4
    expected_arr = np.arange(expected_start, expected_start + num_elements, dtype=np.uint32) ^ MAGIC_SALT
    
    # Przekształć odczytane bajty
    actual_arr = np.frombuffer(read_bytes[:num_elements * 4], dtype=np.uint32)
    diff = (expected_arr != actual_arr)
    corrupted_count = int(np.count_nonzero(diff))
    first_corrupt_idx = int(np.argmax(diff))
    first_corrupt_offset = global_byte_offset + (first_corrupt_idx * 4)
    
    # Sprawdź czy to same zera
    is_all_zeros = bool(np.all(actual_arr == 0))
    
    # Sprawdź czy dane pasują do wcześniejszego adresu (zapętlenie kontrolera)
    wrap_detected = False
    suspected_wrap_boundary = None
    if not is_all_zeros and corrupted_count > 0:
        sample_val = actual_arr[first_corrupt_idx]
        original_idx = int(sample_val ^ MAGIC_SALT)
        suspected_original_offset = original_idx * 4
        # Jeśli odczytany indeks jest mniejszy niż bieżący offset i jest dodatni:
        if 0 <= suspected_original_offset < first_corrupt_offset:
            wrap_detected = True
            suspected_wrap_boundary = first_corrupt_offset - suspected_original_offset
            
    return {
        'corrupted_words': corrupted_count,
        'corrupted_bytes': corrupted_count * 4,
        'first_corrupt_offset': first_corrupt_offset,
        'is_all_zeros': is_all_zeros,
        'wrap_detected': wrap_detected,
        'suspected_wrap_boundary': suspected_wrap_boundary
    }


class DiskTesterEngine:
    """Główny silnik wykonujący zapis, weryfikację i gromadzenie statystyk."""
    
    def __init__(
        self,
        target_path: str,
        total_test_bytes: int,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        block_size: int = DEFAULT_BLOCK_SIZE,
        keep_test_files: bool = False
    ):
        self.target_path = os.path.abspath(target_path)
        self.total_test_bytes = total_test_bytes
        self.chunk_size = chunk_size
        self.block_size = block_size
        self.keep_test_files = keep_test_files
        
        self.test_dir = os.path.join(self.target_path, ".disk_tester_cache")
        self.is_cancelled = False
        
        # Statystyki
        self.write_tracker = SpeedTracker()
        self.read_tracker = SpeedTracker()
        
        self.bytes_written = 0
        self.bytes_verified_ok = 0
        self.bytes_corrupted = 0
        self.corruptions_details: List[Dict[str, Any]] = []
        
        # Lista wygenerowanych plików testowych
        self.test_files: List[Dict[str, Any]] = []
        
        # Wykryte anomalie kontrolera
        self.fake_wrap_detected = False
        self.detected_real_capacity: Optional[int] = None
        self.all_zeros_detected = False

    def cancel(self):
        """Zgłoszenie żądania przerwania testu przez użytkownika."""
        self.is_cancelled = True

    def prepare_test_directory(self):
        """Tworzy katalog na pliki testowe."""
        os.makedirs(self.test_dir, exist_ok=True)

    def cleanup_test_files(self):
        """Usuwa pliki testowe z dysku."""
        if os.path.exists(self.test_dir):
            try:
                shutil.rmtree(self.test_dir)
            except Exception:
                pass

    def calculate_plan(self) -> List[Dict[str, Any]]:
        """Dzieli żądany rozmiar testu na pliki chunk (np. po 1 GB)."""
        plan = []
        remaining = self.total_test_bytes
        file_idx = 0
        global_offset = 0
        
        while remaining > 0:
            this_file_size = min(remaining, self.chunk_size)
            # Wyrównaj do wielokrotności 4 bajtów
            this_file_size = (this_file_size // 4) * 4
            if this_file_size == 0:
                break
                
            filename = f"test_data_{file_idx:05d}.dat"
            filepath = os.path.join(self.test_dir, filename)
            
            plan.append({
                'file_idx': file_idx,
                'filename': filename,
                'filepath': filepath,
                'size': this_file_size,
                'global_offset': global_offset
            })
            
            remaining -= this_file_size
            global_offset += this_file_size
            file_idx += 1
            
        return plan

    def run_write_phase(
        self,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None
    ) -> bool:
        """
        KROK 1: Faza zapisu.
        Wypełnia dysk plikami z unikalnym wzorcem, wymuszając zrzut buforów (fsync).
        """
        self.prepare_test_directory()
        self.test_files = self.calculate_plan()
        self.write_tracker.start()
        self.bytes_written = 0
        
        for item in self.test_files:
            if self.is_cancelled:
                break
                
            filepath = item['filepath']
            target_file_size = item['size']
            file_global_offset = item['global_offset']
            
            written_in_file = 0
            
            try:
                with open(filepath, 'wb') as f:
                    while written_in_file < target_file_size:
                        if self.is_cancelled:
                            break
                            
                        block_len = min(self.block_size, target_file_size - written_in_file)
                        current_global = file_global_offset + written_in_file
                        
                        # Generowanie bufora wzorca
                        buf = generate_pattern_block(current_global, block_len)
                        f.write(buf)
                        
                        written_in_file += block_len
                        self.bytes_written += block_len
                        self.write_tracker.update(self.bytes_written)
                        
                        if progress_callback:
                            stats = self.write_tracker.get_stats()
                            progress_callback({
                                'phase': 'WRITE',
                                'current_bytes': self.bytes_written,
                                'total_bytes': self.total_test_bytes,
                                'percent': (self.bytes_written / self.total_test_bytes) * 100,
                                'current_speed_mbs': stats['instant_speed_mbs'],
                                'avg_speed_mbs': stats['avg_speed_mbs'],
                                'file_idx': item['file_idx'] + 1,
                                'total_files': len(self.test_files),
                                'filename': item['filename']
                            })
                            
                    # Zrzut buforów OS na nośnik fizyczny
                    f.flush()
                    try:
                        os.fsync(f.fileno())
                    except Exception:
                        pass
                        
            except (IOError, OSError) as e:
                # Dysk zapełnił się przedwcześnie lub odmówił zapisu
                item['write_error'] = str(e)
                item['actual_written'] = written_in_file
                break
            else:
                item['actual_written'] = written_in_file

        self.write_tracker.finish()
        return not self.is_cancelled

    def run_verify_phase(
        self,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None
    ) -> bool:
        """
        KROK 2: Faza weryfikacji (odczyt i porównanie).
        Weryfikuje każdy zapisany bajt, wykrywając uszkodzenia i fałszywą pojemność.
        """
        self.read_tracker.start()
        self.bytes_verified_ok = 0
        self.bytes_corrupted = 0
        total_to_verify = self.bytes_written
        processed_bytes = 0
        
        for item in self.test_files:
            if self.is_cancelled:
                break
                
            filepath = item['filepath']
            if not os.path.exists(filepath):
                continue
                
            file_global_offset = item['global_offset']
            actual_size = item.get('actual_written', item['size'])
            read_in_file = 0
            
            try:
                with open(filepath, 'rb') as f:
                    while read_in_file < actual_size:
                        if self.is_cancelled:
                            break
                            
                        block_len = min(self.block_size, actual_size - read_in_file)
                        current_global = file_global_offset + read_in_file
                        
                        raw = f.read(block_len)
                        if len(raw) < block_len:
                            # Przedwczesny koniec pliku
                            missing = block_len - len(raw)
                            self.bytes_corrupted += missing
                            break
                            
                        # Sprawdź dopasowanie za pomocą numpy
                        num_elements = block_len // 4
                        expected_start = current_global // 4
                        expected_arr = np.arange(expected_start, expected_start + num_elements, dtype=np.uint32) ^ MAGIC_SALT
                        actual_arr = np.frombuffer(raw, dtype=np.uint32)
                        
                        if np.array_equal(expected_arr, actual_arr):
                            self.bytes_verified_ok += block_len
                        else:
                            # Wykryto niezgodność danych! Analiza przyczyny
                            analysis = analyze_corruption_pattern(raw, current_global, block_len)
                            corrupt_bytes = analysis['corrupted_bytes']
                            ok_in_block = block_len - corrupt_bytes
                            self.bytes_verified_ok += ok_in_block
                            self.bytes_corrupted += corrupt_bytes
                            
                            if analysis['wrap_detected']:
                                self.fake_wrap_detected = True
                                if self.detected_real_capacity is None:
                                    self.detected_real_capacity = analysis['first_corrupt_offset']
                                    
                            if analysis['is_all_zeros']:
                                self.all_zeros_detected = True
                                
                            if len(self.corruptions_details) < 20:
                                self.corruptions_details.append({
                                    'file': item['filename'],
                                    'offset': current_global,
                                    'analysis': analysis
                                })
                                
                        read_in_file += block_len
                        processed_bytes += block_len
                        self.read_tracker.update(processed_bytes)
                        
                        if progress_callback:
                            stats = self.read_tracker.get_stats()
                            progress_callback({
                                'phase': 'VERIFY',
                                'current_bytes': processed_bytes,
                                'total_bytes': total_to_verify,
                                'percent': (processed_bytes / total_to_verify) * 100 if total_to_verify > 0 else 100,
                                'current_speed_mbs': stats['instant_speed_mbs'],
                                'avg_speed_mbs': stats['avg_speed_mbs'],
                                'verified_ok': self.bytes_verified_ok,
                                'corrupted': self.bytes_corrupted,
                                'file_idx': item['file_idx'] + 1,
                                'total_files': len(self.test_files),
                                'filename': item['filename']
                            })
                            
            except (IOError, OSError) as e:
                item['read_error'] = str(e)
                
        self.read_tracker.finish()
        
        # Sprzątanie po teście (jeśli nie zażądano zachowania plików)
        if not self.keep_test_files:
            self.cleanup_test_files()
            
        return not self.is_cancelled

    def get_summary_report(self) -> Dict[str, Any]:
        """Zwraca skonsolidowany wynik całego testu."""
        write_stats = self.write_tracker.get_stats()
        read_stats = self.read_tracker.get_stats()
        
        is_fake = False
        verdict = "OK"
        verdict_pl = "DYSK SPRAWNY (Pojemność i dane zweryfikowane pomyślnie)"
        
        if self.fake_wrap_detected or (self.bytes_corrupted > 0 and self.bytes_corrupted >= (self.bytes_written * 0.1)):
            is_fake = True
            verdict = "FAKE_DRIVE"
            real_gb = (self.detected_real_capacity or self.bytes_verified_ok) / (1024**3)
            verdict_pl = f"FAŁSZYWY DYSK (Fake Drive)! Rzeczywista pamięć to około {real_gb:.2f} GB."
        elif self.bytes_corrupted > 0:
            verdict = "CORRUPTED"
            verdict_pl = f"USZKODZENIE DANYCH / BAD SECTORS (Błędów: {self.bytes_corrupted / (1024*1024):.2f} MB)"
        elif self.is_cancelled:
            verdict = "CANCELLED"
            verdict_pl = "TEST PRZERWANY PRZEZ UŻYTKOWNIKA"
            
        return {
            'target_path': self.target_path,
            'test_size_bytes': self.total_test_bytes,
            'bytes_written': self.bytes_written,
            'bytes_verified_ok': self.bytes_verified_ok,
            'bytes_corrupted': self.bytes_corrupted,
            'is_fake': is_fake,
            'detected_real_capacity_bytes': self.detected_real_capacity or self.bytes_verified_ok,
            'verdict': verdict,
            'verdict_pl': verdict_pl,
            'write_stats': write_stats,
            'read_stats': read_stats,
            'corruptions_sample': self.corruptions_details
        }
