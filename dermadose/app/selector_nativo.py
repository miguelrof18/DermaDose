"""Native folder picker in a separate process, keeping Tk on its main thread."""
import json
import subprocess
import sys
import threading
from pathlib import Path

_LOCK = threading.Lock()
_SCRIPT = """
import json, sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
try:
    path = filedialog.askdirectory(parent=root, title='DermaDose - Seleccionar carpeta',
                                   initialdir=sys.argv[1] or None, mustexist=True)
    print(json.dumps({'ruta': path or None}))
finally:
    root.destroy()
"""


def choose_folder(initial=""):
    if not isinstance(initial, str):
        raise ValueError("La ruta debe ser texto.")
    if sys.platform != "win32":
        raise ValueError("Este selector requiere Windows. Usa Explorar carpetas.")
    if not _LOCK.acquire(blocking=False):
        raise ValueError("Ya hay un selector de carpetas abierto.")
    try:
        start = initial if initial and Path(initial).is_dir() else ""
        result = subprocess.run(
            [sys.executable, "-c", _SCRIPT, start], capture_output=True,
            text=True, encoding="utf-8", timeout=600,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        if result.returncode:
            raise ValueError("No se pudo abrir el selector de Windows. Usa Explorar carpetas.")
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("El selector de carpetas se cerró por tiempo de espera.") from exc
    finally:
        _LOCK.release()


# Selector moderno de Windows (IFileOpenDialog) con varias carpetas: se pueden marcar arrastrando,
# con Ctrl o con Mayús. Tk no permite elegir más de una carpeta.
_MULTI = r'''
param([string]$Inicial)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -ReferencedAssemblies System.Windows.Forms -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class SelectorCarpetas {
  [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class FileOpenDialog {}
  [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItem {
    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
    void GetParent(out IShellItem si);
    void GetDisplayName(uint sigdn, [MarshalAs(UnmanagedType.LPWStr)] out string name);
    void GetAttributes(uint mask, out uint attribs);
    void Compare(IShellItem si, uint hint, out int order);
  }
  [ComImport, Guid("B63EA76D-1F85-456F-A19C-48159EFA858B"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItemArray {
    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
    void GetPropertyStore(int flags, ref Guid riid, out IntPtr ppv);
    void GetPropertyDescriptionList(IntPtr keyType, ref Guid riid, out IntPtr ppv);
    void GetAttributes(int attribFlags, uint sfgaoMask, out uint attribs);
    void GetCount(out uint count);
    void GetItemAt(uint index, out IShellItem item);
    void EnumItems(out IntPtr ppenum);
  }
  [ComImport, Guid("d57c7288-d4ad-4768-be02-9d969532d960"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFileOpenDialog {
    [PreserveSig] int Show(IntPtr parent);
    void SetFileTypes(uint c, IntPtr f);
    void SetFileTypeIndex(uint i);
    void GetFileTypeIndex(out uint i);
    void Advise(IntPtr e, out uint c);
    void Unadvise(uint c);
    void SetOptions(uint fos);
    void GetOptions(out uint fos);
    void SetDefaultFolder(IShellItem si);
    void SetFolder(IShellItem si);
    void GetFolder(out IShellItem si);
    void GetCurrentSelection(out IShellItem si);
    void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string n);
    void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string n);
    void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string t);
    void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string t);
    void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string t);
    void GetResult(out IShellItem si);
    void AddPlace(IShellItem si, int fdap);
    void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string e);
    void Close(int hr);
    void SetClientGuid(ref Guid g);
    void ClearClientData();
    void SetFilter(IntPtr f);
    void GetResults(out IShellItemArray a);
    void GetSelectedItems(out IShellItemArray a);
  }
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHCreateItemFromParsingName(string path, IntPtr pbc, ref Guid riid, out IShellItem item);

  public static string[] Elegir(string inicial) {
    var dlg = (IFileOpenDialog)new FileOpenDialog();
    dlg.SetOptions(0x20 | 0x40 | 0x200 | 0x800);   // carpetas, sistema de archivos, varias, que existan
    dlg.SetTitle("DermaDose - Seleccionar carpetas (arrastra o usa Ctrl/Mayús para elegir varias)");
    dlg.SetOkButtonLabel("Importar");
    if (!String.IsNullOrEmpty(inicial)) {
      try { Guid iid = typeof(IShellItem).GUID; IShellItem si; SHCreateItemFromParsingName(inicial, IntPtr.Zero, ref iid, out si); dlg.SetFolder(si); } catch {}
    }
    var dueno = new System.Windows.Forms.Form();
    dueno.TopMost = true; dueno.ShowInTaskbar = false; dueno.Opacity = 0; dueno.StartPosition = System.Windows.Forms.FormStartPosition.CenterScreen;
    dueno.Show();
    try {
      int hr = dlg.Show(dueno.Handle);
      if (hr == unchecked((int)0x800704C7)) return new string[0];   // cancelado
      if (hr != 0) Marshal.ThrowExceptionForHR(hr);
      IShellItemArray items; dlg.GetResults(out items);
      uint n; items.GetCount(out n);
      var rutas = new List<string>();
      for (uint i = 0; i < n; i++) { IShellItem it; items.GetItemAt(i, out it); string p; it.GetDisplayName(0x80058000, out p); rutas.Add(p); }
      return rutas.ToArray();
    } finally { dueno.Close(); }
  }
}
"@
foreach ($r in [SelectorCarpetas]::Elegir($Inicial)) { [Console]::Out.WriteLine($r) }
'''


def choose_folders(initial=""):
    """Varias carpetas con el selector de Windows. Si falla, se cae al selector de una sola carpeta."""
    if not isinstance(initial, str):
        raise ValueError("La ruta debe ser texto.")
    if sys.platform != "win32":
        raise ValueError("Este selector requiere Windows. Usa Explorar carpetas.")
    import os
    import tempfile
    if not _LOCK.acquire(blocking=False):
        raise ValueError("Ya hay un selector de carpetas abierto.")
    script = None
    try:
        start = initial if initial and Path(initial).is_dir() else ""
        with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as handle:
            handle.write(_MULTI)
            script = handle.name
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass",
             "-File", script, start],
            capture_output=True, text=True, encoding="utf-8", timeout=600,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode == 0:
            paths = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            return {"rutas": paths, "ruta": paths[0] if paths else None}
    except subprocess.TimeoutExpired as exc:
        raise ValueError("El selector de carpetas se cerró por tiempo de espera.") from exc
    except OSError:
        pass
    finally:
        if script:
            Path(script).unlink(missing_ok=True)
        _LOCK.release()
    single = choose_folder(initial)
    return {"rutas": [single["ruta"]] if single.get("ruta") else [], "ruta": single.get("ruta")}
