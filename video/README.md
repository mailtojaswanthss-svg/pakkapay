# The PakkaPay video

A calm film of just under 3 minutes (2 min 53 s) on made-up data. Every result shown comes from the app or `eval/`.

An invoice is a block in two parts, blue goods and amber GST, which is also the logo. The same 200 blocks rearrange themselves from scene to scene.

| File | What it does |
| --- | --- |
| `script.py` | The words, and the word each picture change waits for (`{cue}`) |
| `capture.py` | Photographs the running demo (`uv run invoiceguard demo --port 8131`) |
| `voice.py` | Finds when each word is said, sets the length of the pauses, starts every scene on a beat |
| `sound.py` | Makes the music and effects from sine waves and noise, so nothing needs a licence |
| `stage.html`, `stage.js` | The 3D scenes (three.js). Every frame depends only on the time |
| `build.py` | Draws the frames in six pieces at once, then adds the sound and subtitles |

`out/` and `shots/` are not committed. To build it again, put the three recordings in `out/voice/` as `main.mp3`, `score.mp3` and `calm.mp3` (the words, and which recording each belongs to, are in `script.py`), then:

```powershell
npm install --prefix video/out/lib three@0.188.0 @fontsource-variable/anek-latin
uv run --no-project --with numpy --with faster-whisper python video/voice.py
uv run --no-project --with numpy --with scipy python video/sound.py
uv run python video/build.py --stills video/out/look
uv run python video/build.py
```

`--stills` draws one picture after each cue, which is the quick way to check a change.

**Credits.** Voice: "Zara" from ElevenLabs (model `eleven_v4`), made on the free plan, which does not allow commercial use and asks that the title of a published video include "elevenlabs.io". Letters: Anek Latin (SIL Open Font License). 3D: three.js (MIT).
