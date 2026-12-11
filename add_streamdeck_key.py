"""Put a Fidget Stock key at slot 1,1 on the "Work - Smarty more" Stream Deck page (below Invoices).
Stream Deck must be closed while this runs."""
import json
import os
import shutil
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = "BCB98260-3244-465A-827D-D2228ED2A99C"
D = Path(os.environ["APPDATA"]) / "Elgato/StreamDeck/ProfilesV3/7ABAF9BA-5695-4B91-986D-1C6D6341AAC1.sdProfile/Profiles" / PAGE
LNK = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Fidget Stock.lnk"
SLOT, IMG = "1,1", "FIDGETSTOCK0000000000000000Z.png"

m = D / "manifest.json"
shutil.copy2(m, HERE / "streamdeck_Smartymore_manifest_backup.json")
data = json.loads(m.read_text(encoding="utf-8"))
actions = data["Controllers"][0]["Actions"]
if SLOT in actions and "Fidget Stock" not in json.dumps(actions[SLOT]):
    raise SystemExit(f"slot {SLOT} is already used - not touching it")
(D / "Images").mkdir(exist_ok=True)
shutil.copy2(HERE / "streamdeck_key.png", D / "Images" / IMG)
actions[SLOT] = {
    "ActionID": str(uuid.uuid4()), "LinkedTitle": False, "Name": "Open",
    "Plugin": {"Name": "Open", "UUID": "com.elgato.streamdeck.system.open", "Version": "1.0"},
    "Resources": None,
    "Settings": {"path": f"\"{LNK}\"".replace("/", "\\")},
    "State": 0,
    "States": [{"FontFamily": "", "FontSize": 10, "FontStyle": "", "FontUnderline": False,
                "Image": f"Images/{IMG}", "OutlineThickness": 2, "ShowTitle": True,
                "Title": "Fidget\nStock", "TitleAlignment": "bottom", "TitleColor": "#ffffff"}],
    "UUID": "com.elgato.streamdeck.system.open",
}
m.write_text(json.dumps(data), encoding="utf-8")
print("added Fidget Stock to Work - Smarty more slot", SLOT)
