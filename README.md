# text_kurzor

Windows aplikácia, ktorá zobrazuje animovaný text, farebné emoji/obrázky alebo vlastné PNG/GIF ikony sledujúce kurzor myši.

## Funkcie
- **3 štýly pohybu:** pružná reťaz (`chain_align`), kopírovanie dráhy (`path_snake`) a miznúca stopa (`fade_trail`).
- **Vstavané animované obrázky:** srdiečka, smajlíky, motýle, hviezdičky, kvietky, plamienky, labky a vianočné symboly (`🎄 ❄ 🎁 ⛄ 🎅 🔔`).
- **Vlastné obrázky:** podpora lokálnych `.png` a `.gif` súborov cez `[IMG:cesta]`.
- **Vzhľad:** výber písma, farby, dúhový efekt, tieň písma, vlnenie a skrytie pri nečinnosti.
- **System Tray a skratky:** beží na pozadí pri hodinách; `Ctrl+Alt+K` otvorí nastavenia, `Win+Shift+M` zapne/pozastaví efekt.

## Inštalácia
Stiahnite si najnovší `text_kurzor_Setup.exe` zo sekcie **Releases** a spustite inštalátor.
Pri inštalácii si môžete zvoliť automatické spustenie po štarte Windows (`--minimized`).

## Zostavenie zo zdrojového kódu
Vyžaduje Python 3.12+ (len štandardná knižnica `tkinter` + Win32 API cez `ctypes`):

```powershell
python kurzor_hadik.py
```

Zostavenie `.exe` a inštalátora (PyInstaller + Inno Setup 6):

```powershell
python -m PyInstaller --noconfirm --clean text_kurzor.spec
iscc text_kurzor_installer.iss
```
