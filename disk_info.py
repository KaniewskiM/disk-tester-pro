"""
Moduł do wykrywania i pobierania szczegółowych informacji sprzętowych
oraz logicznych o dyskach w systemie Windows (i ogólnie w systemie operacyjnym).
"""

import sys
import os
import ctypes
from ctypes import wintypes
from typing import Dict, List, Optional, Any
import psutil

try:
    import wmi
    HAS_WMI = True
except ImportError:
    HAS_WMI = False


def format_bytes(num_bytes: Optional[int]) -> str:
    """Konwertuje liczbę bajtów na czytelną dla człowieka reprezentację (B, KB, MB, GB, TB)."""
    if num_bytes is None:
        return "N/A"
    if num_bytes < 0:
        return "0 B"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB', 'PB']:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.2f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f} PB"


def get_volume_information(path: str) -> Dict[str, Any]:
    """Pobiera informacje o woluminie za pomocą Windows API GetVolumeInformationW."""
    if sys.platform != 'win32':
        return {}
    
    root = os.path.splitdrive(os.path.abspath(path))[0]
    if root and not root.endswith('\\'):
        root += '\\'
    
    vol_name = ctypes.create_unicode_buffer(1024)
    fs_name = ctypes.create_unicode_buffer(1024)
    serial_num = wintypes.DWORD()
    max_len = wintypes.DWORD()
    flags = wintypes.DWORD()
    
    try:
        res = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root),
            vol_name, len(vol_name),
            ctypes.byref(serial_num),
            ctypes.byref(max_len),
            ctypes.byref(flags),
            fs_name, len(fs_name)
        )
        if res:
            return {
                'volume_name': vol_name.value or "(Brak etykiety)",
                'fs_type': fs_name.value or "Nieznany",
                'volume_serial': hex(serial_num.value),
                'max_path_length': max_len.value
            }
    except Exception:
        pass
    return {'volume_name': "(Brak etykiety)", 'fs_type': "Nieznany"}


def get_cluster_and_sector_info(path: str) -> Dict[str, Any]:
    """Pobiera rozmiar klastra oraz sektora za pomocą Windows API GetDiskFreeSpaceW."""
    if sys.platform != 'win32':
        return {}
        
    root = os.path.splitdrive(os.path.abspath(path))[0]
    if root and not root.endswith('\\'):
        root += '\\'
        
    spc = wintypes.DWORD()
    bps = wintypes.DWORD()
    fc = wintypes.DWORD()
    tc = wintypes.DWORD()
    
    try:
        res = ctypes.windll.kernel32.GetDiskFreeSpaceW(
            ctypes.c_wchar_p(root),
            ctypes.byref(spc),
            ctypes.byref(bps),
            ctypes.byref(fc),
            ctypes.byref(tc)
        )
        if res:
            cluster_bytes = spc.value * bps.value
            return {
                'sectors_per_cluster': spc.value,
                'bytes_per_sector': bps.value,
                'cluster_size_bytes': cluster_bytes,
                'cluster_size_str': format_bytes(cluster_bytes),
                'total_clusters': tc.value,
                'free_clusters': fc.value
            }
    except Exception:
        pass
    return {}


def get_hardware_disk_info(drive_letter: str) -> Dict[str, Any]:
    """
    Znajduje fizyczny dysk odpowiadający podanej literze dysku (np. 'E:' lub 'E:\\')
    używając zapytań WMI.
    """
    if sys.platform != 'win32' or not HAS_WMI:
        return {}
        
    clean_letter = drive_letter.rstrip('\\/').upper()
    if not clean_letter.endswith(':'):
        clean_letter += ':'
        
    try:
        c = wmi.WMI()
        for ld in c.Win32_LogicalDisk(DeviceID=clean_letter):
            for part in ld.associators('Win32_LogicalDiskToPartition'):
                for disk in part.associators('Win32_DiskDriveToDiskPartition'):
                    size_val = int(disk.Size) if disk.Size else None
                    return {
                        'model': disk.Model.strip() if disk.Model else "Nieznany model",
                        'interface_type': disk.InterfaceType.strip() if disk.InterfaceType else "Nieznany",
                        'media_type': disk.MediaType.strip() if disk.MediaType else "Nieznany",
                        'serial_number': disk.SerialNumber.strip() if disk.SerialNumber else "Brak/Ukryty",
                        'raw_capacity_bytes': size_val,
                        'raw_capacity_str': format_bytes(size_val),
                        'device_id': disk.DeviceID,
                        'pnp_device_id': disk.PNPDeviceID,
                        'partitions_count': disk.Partitions
                    }
    except Exception:
        pass
    return {}


def list_available_drives() -> List[Dict[str, Any]]:
    """
    Wyszukuje wszystkie dostępne w systemie partycje i dyski,
    łącząc dane logiczne (zajętość, system plików) oraz sprzętowe (model, interfejs).
    """
    drives = []
    
    # Inicjalizacja WMI raz dla całego skanowania (jeśli dostępne)
    wmi_obj = None
    if sys.platform == 'win32' and HAS_WMI:
        try:
            wmi_obj = wmi.WMI()
        except Exception:
            pass

    for part in psutil.disk_partitions(all=False):
        mount = part.mountpoint
        device = part.device
        fstype = part.fstype
        opts = part.opts
        
        # Ignoruj wirtualne pętle lub puste napędy CD-ROM
        if 'cdrom' in opts.lower():
            continue
            
        usage_total = None
        usage_used = None
        usage_free = None
        usage_percent = None
        is_accessible = True
        error_msg = None
        
        try:
            usage = psutil.disk_usage(mount)
            usage_total = usage.total
            usage_used = usage.used
            usage_free = usage.free
            usage_percent = usage.percent
        except Exception as e:
            is_accessible = False
            error_msg = str(e)
            
        vol_info = get_volume_information(mount) if is_accessible else {}
        cluster_info = get_cluster_and_sector_info(mount) if is_accessible else {}
        
        # Próba mapowania na sprzętowy model
        hw_info = {}
        if is_accessible and wmi_obj:
            try:
                letter = os.path.splitdrive(mount)[0].upper()
                for ld in wmi_obj.Win32_LogicalDisk(DeviceID=letter):
                    for p in ld.associators('Win32_LogicalDiskToPartition'):
                        for d in p.associators('Win32_DiskDriveToDiskPartition'):
                            hw_info = {
                                'model': d.Model.strip() if d.Model else "Nieznany",
                                'interface_type': d.InterfaceType.strip() if d.InterfaceType else "Nieznany",
                                'media_type': d.MediaType.strip() if d.MediaType else "Nieznany",
                                'serial_number': d.SerialNumber.strip() if d.SerialNumber else "Brak/Ukryty",
                                'raw_capacity_bytes': int(d.Size) if d.Size else None,
                                'raw_capacity_str': format_bytes(int(d.Size)) if d.Size else "N/A",
                                'device_id': d.DeviceID
                            }
                            break
            except Exception:
                pass

        drive_data = {
            'mountpoint': mount,
            'device': device,
            'fstype': vol_info.get('fs_type') or fstype or "Nieznany",
            'volume_name': vol_info.get('volume_name', ''),
            'is_accessible': is_accessible,
            'error_msg': error_msg,
            'total_bytes': usage_total,
            'total_str': format_bytes(usage_total),
            'free_bytes': usage_free,
            'free_str': format_bytes(usage_free),
            'used_bytes': usage_used,
            'used_str': format_bytes(usage_used),
            'percent_used': usage_percent,
            'cluster_info': cluster_info,
            'hardware': hw_info,
            'is_removable': 'removable' in opts.lower() or hw_info.get('interface_type', '').upper() == 'USB'
        }
        drives.append(drive_data)
        
    return drives


def get_target_full_info(target_path: str) -> Dict[str, Any]:
    """Pobiera pełną specyfikację dysku na którym leży target_path."""
    abs_path = os.path.abspath(target_path)
    drive_letter = os.path.splitdrive(abs_path)[0]
    
    vol_info = get_volume_information(abs_path)
    cluster_info = get_cluster_and_sector_info(abs_path)
    hw_info = get_hardware_disk_info(drive_letter)
    
    usage_total = None
    usage_free = None
    usage_used = None
    try:
        u = psutil.disk_usage(abs_path)
        usage_total = u.total
        usage_free = u.free
        usage_used = u.used
    except Exception:
        pass
        
    return {
        'target_path': abs_path,
        'drive_letter': drive_letter,
        'volume_info': vol_info,
        'cluster_info': cluster_info,
        'hardware': hw_info,
        'usage': {
            'total_bytes': usage_total,
            'total_str': format_bytes(usage_total),
            'free_bytes': usage_free,
            'free_str': format_bytes(usage_free),
            'used_bytes': usage_used,
            'used_str': format_bytes(usage_used)
        }
    }
