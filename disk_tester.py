#!/usr/bin/env python3
"""
Główny program do testowania rzeczywistej pojemności, integralności danych
oraz wydajności dysków (HDD, SSD, pendrive'y USB, karty pamięci SD).
Wykrywa podrobione nośniki (fake flash drives) oraz uszkodzone sektory.
"""

import sys
import os
import re
import signal
from typing import Optional, Dict, Any

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.prompt import Prompt, Confirm
from rich.progress import (
    Progress,
    TextColumn,
    BarColumn,
    TaskProgressColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn
)
from rich import box

from disk_info import list_available_drives, get_target_full_info, format_bytes
from tester import DiskTesterEngine, DEFAULT_CHUNK_SIZE, DEFAULT_BLOCK_SIZE
from reporter import DiskReporter

console = Console()


def parse_size_string(size_str: str, max_free_bytes: int) -> int:
    """
    Konwertuje napis np. '500MB', '10GB', '4.5G', 'full' na liczbę bajtów.
    Zostawia margines bezpieczeństwa 50 MB przy wyborze 'full'.
    """
    clean = size_str.strip().lower()
    SAFETY_MARGIN = 50 * 1024 * 1024  # 50 MB
    
    if clean in ['full', 'max', 'cale', 'całe', 'all']:
        usable = max(0, max_free_bytes - SAFETY_MARGIN)
        if usable == 0:
            return max_free_bytes
        return usable
        
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([a-z]+)?$", clean)
    if not match:
        raise ValueError(f"Niepoprawny format rozmiaru: '{size_str}'. Użyj np. 500MB, 10GB, full.")
        
    value = float(match.group(1))
    unit = (match.group(2) or 'b').lower()
    
    multipliers = {
        'b': 1,
        'k': 1024,
        'kb': 1024,
        'm': 1024**2,
        'mb': 1024**2,
        'g': 1024**3,
        'gb': 1024**3,
        't': 1024**4,
        'tb': 1024**4,
    }
    
    if unit not in multipliers:
        raise ValueError(f"Nieznana jednostka: '{unit}'. Dostępne: MB, GB, TB.")
        
    bytes_val = int(value * multipliers[unit])
    return bytes_val


def interactive_drive_selection() -> str:
    """Wyświetla interaktywną listę wykrytych dysków i pyta użytkownika o wybór."""
    drives = list_available_drives()
    
    console.print(Panel(
        "[bold cyan]DISK TESTER PRO - TEST RZECZYWISTEJ POJEMNOŚCI I PRZESYŁU[/bold cyan]\n"
        "[dim]Wykrywanie podrobionych pendrive'ów/SSD oraz test prędkości zapisu i odczytu[/dim]",
        box=box.DOUBLE,
        border_style="cyan"
    ))
    
    table = Table(box=box.ROUNDED, title="[bold]Wykryte dyski i partycje w systemie[/bold]")
    table.add_column("Nr", justify="center", style="bold yellow", width=4)
    table.add_column("Dysk", style="bold green", width=6)
    table.add_column("Etykieta", width=14)
    table.add_column("Model sprzętowy", style="bright_white")
    table.add_column("Interfejs", style="cyan", width=10)
    table.add_column("System", width=8)
    table.add_column("Wolne / Całkowite", justify="right")
    table.add_column("Typ", style="magenta", width=10)
    
    valid_drives = []
    idx = 1
    for d in drives:
        if not d['is_accessible']:
            continue
        valid_drives.append(d)
        
        hw = d['hardware']
        model = hw.get('model', 'Dysk standardowy')
        interface = hw.get('interface_type', 'N/A')
        removable_label = "USB / Removable" if d['is_removable'] else "Lokalny"
        
        table.add_row(
            str(idx),
            d['mountpoint'],
            d['volume_name'] or "-",
            model,
            interface,
            d['fstype'],
            f"{d['free_str']} / {d['total_str']}",
            removable_label
        )
        idx += 1
        
    console.print(table)
    console.print()
    
    if not valid_drives:
        console.print("[bold red]Nie znaleziono żadnych dostępnych dysków z prawidłowymi uprawnieniami![/bold red]")
        sys.exit(1)
        
    while True:
        choice = Prompt.ask(
            f"[bold yellow]Wybierz numer dysku (1-{len(valid_drives)}) lub podaj ścieżkę katalogu[/bold yellow]",
            default="1"
        )
        if choice.isdigit():
            num = int(choice)
            if 1 <= num <= len(valid_drives):
                return valid_drives[num - 1]['mountpoint']
        elif os.path.exists(choice):
            return choice
            
        console.print("[red]Niepoprawny wybór. Spróbuj ponownie.[/red]")


def run_test_session(
    target_path: str,
    size_str: Optional[str] = None,
    keep_files: bool = False,
    report_dir: Optional[str] = None
):
    """Przeprowadza pełną sesję testową (przygotowanie, zapis, weryfikacja, raport)."""
    reporter = DiskReporter(console)
    
    # 1. Sprawdzenie informacji o dysku docelowym
    drive_info = get_target_full_info(target_path)
    reporter.print_drive_banner(drive_info)
    
    free_bytes = drive_info.get('usage', {}).get('free_bytes')
    if free_bytes is None or free_bytes <= 0:
        console.print(f"[bold red]Błąd: Nie można określić wolnego miejsca lub dysk jest zapełniony na ścieżce: {target_path}[/bold red]")
        sys.exit(1)
        
    # 2. Określenie rozmiaru testu
    if not size_str:
        console.print("\n[bold cyan]Wybierz zakres testu:[/bold cyan]")
        console.print(f"  [bold][1][/bold] Całe wolne miejsce ({drive_info['usage']['free_str']}) - [green]Zalecane dla wykrycia fałszywych pojemności[/green]")
        console.print("  [bold][2][/bold] 1 GB (Szybka weryfikacja nośnika i transferu)")
        console.print("  [bold][3][/bold] 4 GB (Standardowy test integralności)")
        console.print("  [bold][4][/bold] Własny rozmiar (np. 500MB, 16GB)")
        
        choice = Prompt.ask("[yellow]Twój wybór[/yellow]", choices=["1", "2", "3", "4"], default="1")
        if choice == "1":
            size_str = "full"
        elif choice == "2":
            size_str = "1GB"
        elif choice == "3":
            size_str = "4GB"
        else:
            size_str = Prompt.ask("[yellow]Podaj rozmiar (np. 250MB, 8GB, full)[/yellow]", default="2GB")
            
    try:
        test_bytes = parse_size_string(size_str, free_bytes)
    except ValueError as e:
        console.print(f"[bold red]Błąd:[/bold red] {e}")
        sys.exit(1)
        
    if test_bytes > free_bytes:
        console.print(
            f"[bold yellow]Ostrzeżenie: Żądany rozmiar ({format_bytes(test_bytes)}) przekracza wolne miejsce ({format_bytes(free_bytes)}).[/bold yellow]"
        )
        if not Confirm.ask("Czy zmniejszyć rozmiar do dostępnego wolnego miejsca?", default=True):
            sys.exit(0)
        test_bytes = max(0, free_bytes - (50 * 1024 * 1024))
        
    if test_bytes <= 0:
        console.print("[bold red]Błąd: Rozmiar do przetestowania musi być większy niż 0![/bold red]")
        sys.exit(1)
        
    console.print(f"\n[bold green]Rozpoczynam test rozmiaru:[/bold green] [bold white]{format_bytes(test_bytes)}[/bold white]")
    console.print(f"[dim]Katalog tymczasowy: {os.path.join(target_path, '.disk_tester_cache')}[/dim]")
    
    # 3. Konfiguracja silnika
    engine = DiskTesterEngine(
        target_path=target_path,
        total_test_bytes=test_bytes,
        chunk_size=DEFAULT_CHUNK_SIZE,
        block_size=DEFAULT_BLOCK_SIZE,
        keep_test_files=keep_files
    )
    
    # Obsługa przerwania przez Ctrl+C
    def sigint_handler(sig, frame):
        console.print("\n[bold yellow]Wykryto przerwanie (Ctrl+C). Zatrzymywanie silnika...[/bold yellow]")
        engine.cancel()
        
    signal.signal(signal.SIGINT, sigint_handler)

    # 4. Faza 1: Zapis
    with Progress(
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(bar_width=40),
        TaskProgressColumn(),
        TransferSpeedColumn(),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=False
    ) as progress:
        task_write = progress.add_task("[bold cyan]Zapisywanie wzorca (Write)...", total=test_bytes)
        
        def write_callback(stats: Dict[str, Any]):
            progress.update(
                task_write,
                completed=stats['current_bytes'],
                description=f"[cyan]Zapis pliku {stats['file_idx']}/{stats['total_files']} ({stats['current_speed_mbs']:.1f} MB/s)"
            )
            
        success_write = engine.run_write_phase(progress_callback=write_callback)
        progress.update(task_write, completed=engine.bytes_written, description="[bold green]Zapis zakończony pomyślnie")

    if engine.is_cancelled:
        console.print("[yellow]Test został przerwany w fazie zapisu.[/yellow]")
        if not keep_files:
            engine.cleanup_test_files()
        return

    # 5. Faza 2: Odczyt i Weryfikacja
    console.print()
    with Progress(
        TextColumn("[bold magenta]{task.description}"),
        BarColumn(bar_width=40),
        TaskProgressColumn(),
        TransferSpeedColumn(),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=False
    ) as progress:
        total_to_verify = engine.bytes_written
        task_verify = progress.add_task("[bold magenta]Odczyt i weryfikacja danych (Verify)...", total=total_to_verify)
        
        def verify_callback(stats: Dict[str, Any]):
            corrupt = stats.get('corrupted', 0)
            err_str = f" [red]Błędów: {format_bytes(corrupt)}[/red]" if corrupt > 0 else ""
            progress.update(
                task_verify,
                completed=stats['current_bytes'],
                description=f"[magenta]Weryfikacja {stats['file_idx']}/{stats['total_files']} ({stats['current_speed_mbs']:.1f} MB/s){err_str}"
            )
            
        success_verify = engine.run_verify_phase(progress_callback=verify_callback)
        progress.update(task_verify, completed=engine.bytes_verified_ok + engine.bytes_corrupted, description="[bold green]Weryfikacja zakończona")

    # 6. Prezentacja wyników i werdyktu
    summary = engine.get_summary_report()
    reporter.print_final_summary(drive_info, summary)
    
    # 7. Zapis raportów
    out_dir = report_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")
    txt_file, json_file = reporter.save_reports(out_dir, drive_info, summary)
    console.print(f"[bold green]Raporty zostały zapisane w katalogu:[/bold green]")
    console.print(f"  - Tekstowy: [cyan]{txt_file}[/cyan]")
    console.print(f"  - JSON:     [cyan]{json_file}[/cyan]\n")


def main():
    import argparse
    parser = argparse.ArgumentParser(
        description="Program do testowania rzeczywistej pojemności dysku, weryfikacji integralności i statystyk transferu."
    )
    parser.add_argument(
        "-t", "--target",
        type=str,
        help="Ścieżka do dysku lub katalogu (np. E:\\ lub D:\\dysk)"
    )
    parser.add_argument(
        "-s", "--size",
        type=str,
        help="Rozmiar testu (np. 500MB, 8GB, full)"
    )
    parser.add_argument(
        "--keep-files",
        action="store_true",
        help="Nie usuwaj plików testowych po zakończeniu weryfikacji"
    )
    parser.add_argument(
        "--report-dir",
        type=str,
        help="Katalog na raporty TXT i JSON (domyślnie podkatalog reports obok programu)"
    )
    
    args = parser.parse_args()
    
    target_drive = args.target
    if not target_drive:
        target_drive = interactive_drive_selection()
        
    run_test_session(
        target_path=target_drive,
        size_str=args.size,
        keep_files=args.keep_files,
        report_dir=args.report_dir
    )


if __name__ == "__main__":
    main()
