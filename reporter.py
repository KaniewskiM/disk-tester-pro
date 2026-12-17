"""
Moduł raportowania i wizualizacji wyników testu dysku.
Tworzy tabele w konsoli (Rich) oraz eksportuje raporty w formatach TXT i JSON.
"""

import os
import json
import datetime
from typing import Dict, Any

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich import box

from disk_info import format_bytes


class DiskReporter:
    """Zarządza prezentacją wyników w terminalu oraz zapisem raportów do plików."""
    
    def __init__(self, console: Console = None):
        self.console = console or Console()

    def print_drive_banner(self, drive_info: Dict[str, Any]):
        """Wyświetla panel powitalny ze szczegółami sprzętowymi dysku przed rozpoczęciem."""
        hw = drive_info.get('hardware', {})
        usage = drive_info.get('usage', {})
        vol = drive_info.get('volume_info', {})
        cluster = drive_info.get('cluster_info', {})
        
        table = Table(box=box.ROUNDED, show_header=False, expand=True)
        table.add_column("Parametr", style="bold cyan", width=25)
        table.add_column("Wartość", style="bright_white")
        
        table.add_row("Ścieżka testowa", str(drive_info.get('target_path', 'N/A')))
        table.add_row("Model urządzenia", hw.get('model', 'Nieznany sprzętowo'))
        table.add_row("Typ interfejsu / magistrali", hw.get('interface_type', 'N/A'))
        table.add_row("Numer seryjny dysku", hw.get('serial_number', 'N/A'))
        table.add_row("System plików", f"{vol.get('fs_type', 'N/A')} (Etykieta: {vol.get('volume_name', 'Brak')})")
        table.add_row("Rozmiar klastra", cluster.get('cluster_size_str', 'N/A'))
        table.add_row("Deklarowana pojemność całkowita", usage.get('total_str', 'N/A'))
        table.add_row("Dostępne wolne miejsce", usage.get('free_str', 'N/A'))
        
        panel = Panel(
            table,
            title="[bold blue] SPECYFIKACJA URZĄDZENIA I DYSKU [/bold blue]",
            subtitle="[dim]Weryfikacja danych sprzętowych i partycji[/dim]",
            border_style="blue"
        )
        self.console.print(panel)

    def print_final_summary(self, drive_info: Dict[str, Any], test_summary: Dict[str, Any]):
        """Wyświetla ostateczne podsumowanie testu w terminalu."""
        write_st = test_summary.get('write_stats', {})
        read_st = test_summary.get('read_stats', {})
        verdict = test_summary.get('verdict', 'UNKNOWN')
        verdict_pl = test_summary.get('verdict_pl', '')
        
        # Kolor i styl werdyktu
        if verdict == "OK":
            style_verdict = "bold green"
            title_verdict = " STATUS: DYSK ORYGINALNY I SPRAWNY "
        elif verdict == "FAKE_DRIVE":
            style_verdict = "bold white on red"
            title_verdict = " ALARM: WYKRYTO PODROBIONY DYSK (FAKE CAPACITY)! "
        elif verdict == "CORRUPTED":
            style_verdict = "bold red"
            title_verdict = " UWAGA: WYKRYTO BŁĘDY ODCZYTU / BAD SECTORS "
        else:
            style_verdict = "bold yellow"
            title_verdict = " STATUS: TEST PRZERWANY "

        # 1. Tabela transferów i statystyk
        table_perf = Table(box=box.HEAVY_EDGE, title="[bold]Podsumowanie Prędkości i Przesyłów[/bold]")
        table_perf.add_column("Faza", style="bold cyan")
        table_perf.add_column("Rozmiar", justify="right")
        table_perf.add_column("Czas", justify="right")
        table_perf.add_column("Średnia prędkość", justify="right", style="bold")
        table_perf.add_column("Min prędkość", justify="right")
        table_perf.add_column("Max (Peak)", justify="right")

        table_perf.add_row(
            "Zapis (Write)",
            format_bytes(write_st.get('total_bytes', 0)),
            f"{write_st.get('elapsed_seconds', 0):.1f} s",
            f"{write_st.get('avg_speed_mbs', 0):.2f} MB/s",
            f"{write_st.get('min_speed_mbs', 0):.2f} MB/s",
            f"{write_st.get('max_speed_mbs', 0):.2f} MB/s"
        )
        table_perf.add_row(
            "Odczyt (Read & Verify)",
            format_bytes(read_st.get('total_bytes', 0)),
            f"{read_st.get('elapsed_seconds', 0):.1f} s",
            f"{read_st.get('avg_speed_mbs', 0):.2f} MB/s",
            f"{read_st.get('min_speed_mbs', 0):.2f} MB/s",
            f"{read_st.get('max_speed_mbs', 0):.2f} MB/s"
        )

        # 2. Tabela integralności danych
        table_data = Table(box=box.SIMPLE_HEAD, title="[bold]Weryfikacja Integralności Danych i Pojemności[/bold]")
        table_data.add_column("Wskaźnik", style="bold")
        table_data.add_column("Wartość", style="bright_white")

        total_tested = test_summary.get('bytes_written', 0)
        ok_bytes = test_summary.get('bytes_verified_ok', 0)
        corrupted_bytes = test_summary.get('bytes_corrupted', 0)
        ok_pct = (ok_bytes / total_tested * 100) if total_tested > 0 else 0
        
        table_data.add_row("Przetestowano", format_bytes(total_tested))
        table_data.add_row("Poprawne bajty (Integralność OK)", f"{format_bytes(ok_bytes)} ([green]{ok_pct:.2f}%[/green])")
        
        if corrupted_bytes > 0:
            table_data.add_row("Uszkodzone / nadpisane bajty", f"[bold red]{format_bytes(corrupted_bytes)}[/bold red]")
        else:
            table_data.add_row("Uszkodzone / nadpisane bajty", "[green]0 B (Brak błędów)[/green]")
            
        real_cap = test_summary.get('detected_real_capacity_bytes', ok_bytes)
        table_data.add_row("Rzeczywista użyteczna pojemność", f"[bold magenta]{format_bytes(real_cap)}[/bold magenta]")

        self.console.print("\n")
        self.console.print(table_perf)
        self.console.print("\n")
        self.console.print(table_data)
        self.console.print("\n")

        # Werdykt
        verdict_panel = Panel(
            Text(f"\n{verdict_pl}\n", justify="center", style=style_verdict),
            title=f"[{style_verdict}]{title_verdict}[/{style_verdict}]",
            border_style="red" if verdict == "FAKE_DRIVE" else ("green" if verdict == "OK" else "yellow")
        )
        self.console.print(verdict_panel)

    def save_reports(
        self,
        output_dir: str,
        drive_info: Dict[str, Any],
        test_summary: Dict[str, Any]
    ) -> Tuple_Paths:
        """Zapisuje raport tekstowy (.txt) oraz maszynowy (.json)."""
        os.makedirs(output_dir, exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        txt_path = os.path.join(output_dir, f"raport_testu_dysku_{timestamp}.txt")
        json_path = os.path.join(output_dir, f"raport_testu_dysku_{timestamp}.json")
        
        full_report_data = {
            'generated_at': datetime.datetime.now().isoformat(),
            'drive_info': drive_info,
            'test_summary': test_summary
        }
        
        # 1. Zapis JSON
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(full_report_data, f, indent=4, ensure_ascii=False)
            
        # 2. Zapis czytelnego raportu TXT
        hw = drive_info.get('hardware', {})
        usage = drive_info.get('usage', {})
        vol = drive_info.get('volume_info', {})
        cluster = drive_info.get('cluster_info', {})
        w_st = test_summary.get('write_stats', {})
        r_st = test_summary.get('read_stats', {})
        
        txt_content = f"""================================================================================
                    RAPORT TESTU RZECZYWISTEJ POJEMNOŚCI I WYDAJNOŚCI DYSKU
================================================================================
Data testu:                 {datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
Ścieżka docelowa:           {drive_info.get('target_path', 'N/A')}

[1. INFORMACJE SPRZĘTOWE ORAZ SYSTEMU PLIKÓW]
--------------------------------------------------------------------------------
Model dysku:                {hw.get('model', 'N/A')}
Interfejs / Magistrala:     {hw.get('interface_type', 'N/A')}
Numer seryjny:              {hw.get('serial_number', 'N/A')}
System plików:              {vol.get('fs_type', 'N/A')} (Etykieta: {vol.get('volume_name', 'Brak')})
Rozmiar sektora:            {cluster.get('bytes_per_sector', 'N/A')} B
Rozmiar klastra:            {cluster.get('cluster_size_str', 'N/A')}
Pojemność zgłaszana (OS):   {usage.get('total_str', 'N/A')} ({usage.get('total_bytes', 0)} B)
Wolne miejsce przed testem: {usage.get('free_str', 'N/A')}

[2. WYNIKI TESTU PRZESYŁU (WYDAJNOŚĆ / PRĘDKOŚĆ)]
--------------------------------------------------------------------------------
FAZA ZAPISU (Write):
  - Zapisany rozmiar:       {format_bytes(w_st.get('total_bytes', 0))}
  - Czas trwania:           {w_st.get('elapsed_seconds', 0):.2f} s
  - Średnia prędkość:       {w_st.get('avg_speed_mbs', 0):.2f} MB/s
  - Minimalna prędkość:     {w_st.get('min_speed_mbs', 0):.2f} MB/s
  - Maksymalna (Peak):      {w_st.get('max_speed_mbs', 0):.2f} MB/s

FAZA ODCZYTU I WERYFIKACJI (Read & Verify):
  - Odczytany rozmiar:      {format_bytes(r_st.get('total_bytes', 0))}
  - Czas trwania:           {r_st.get('elapsed_seconds', 0):.2f} s
  - Średnia prędkość:       {r_st.get('avg_speed_mbs', 0):.2f} MB/s
  - Minimalna prędkość:     {r_st.get('min_speed_mbs', 0):.2f} MB/s
  - Maksymalna (Peak):      {r_st.get('max_speed_mbs', 0):.2f} MB/s

[3. WERYFIKACJA INTEGRALNOŚCI DANYCH I RZECZYWISTEJ POJEMNOŚCI]
--------------------------------------------------------------------------------
Przetestowano danych:       {format_bytes(test_summary.get('bytes_written', 0))}
Prawidłowe dane (OK):       {format_bytes(test_summary.get('bytes_verified_ok', 0))}
Uszkodzone / błędne dane:   {format_bytes(test_summary.get('bytes_corrupted', 0))}
Rzeczywista pojemność:      {format_bytes(test_summary.get('detected_real_capacity_bytes', 0))}

DIAGNOZA I WERDYKT:
>>> {test_summary.get('verdict_pl', 'Brak werdyktu')} <<<
================================================================================
"""
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(txt_content)
            
        return txt_path, json_path


Tuple_Paths = tuple
