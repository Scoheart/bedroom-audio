# Run with the pinned dependencies installed in the active virtual environment.
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all

source=Path(SPECPATH)
datas=[(str(source/"assets"),"assets"),(str(source/'bedroom.ico'),'.'),
       (str(source/'Repair-HomePod-Network.ps1'),'.')]
binaries=[]
hiddenimports=['_miniaudio','_cffi_backend']
for package in ('pyatv','av','pyaudiowpatch','miniaudio','pycaw','comtypes'):
    found_data,found_binaries,found_imports=collect_all(package,include_py_files=False,
        filter_submodules=lambda name: not any(part in {'test','tests','__main__'} for part in name.split('.')),
        exclude_datas=['**/test/**','**/tests/**','**/__pycache__/**'])
    datas+=found_data;binaries+=found_binaries;hiddenimports+=found_imports

a=Analysis([str(source/'app.py'), str(source/'cli.py')],pathex=[str(source)],
    binaries=binaries,datas=datas,hiddenimports=hiddenimports,
    excludes=['numpy','pytest','IPython','tkinter','PySide6.QtQml','PySide6.QtQuick'],noarchive=False)
pyz=PYZ(a.pure)
# Both launchers share one dependency tree. Keep the console entry independent
# of the executable's file name and omit GUI runtime hooks from the console.
hooks = [item for item in a.scripts if item[0] not in ('app', 'cli')]
entries = {item[0]: item for item in a.scripts if item[0] in ('app', 'cli')}
console_hooks = [item for item in hooks if 'pyside6' not in item[0]]
exe=EXE(pyz,hooks + [entries['app']],[],exclude_binaries=True,name='BedroomAudio',
    debug=False,bootloader_ignore_signals=False,strip=False,upx=False,
    console=False,icon=str(source/'bedroom.ico'))
cli=EXE(pyz,console_hooks + [entries['cli']],[],exclude_binaries=True,name='bedroom',
    debug=False,bootloader_ignore_signals=False,strip=False,upx=False,
    console=True,icon=str(source/'bedroom.ico'))
collection=COLLECT(exe,cli,a.binaries,a.datas,strip=False,upx=False,name='BedroomAudio')
