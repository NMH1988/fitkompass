[Testing](../TESTING.md) · [Tester sheet](TESTER_SHEET.md) · [Tasks and questions](TASKS_AND_QUESTIONS.md)

# FitKompass user test: how to run a session

Drafted by Claude for T11.12b; the owner ran the three sessions by it (O23), except as the setup in `docs/TESTING.md` says (masked tracing not checked, its step 3; whether anyone spoke while a voice note recorded not recorded, step 4 of a session; no check for a leftover store after the last tester).

## Before the first tester

1. Each tester has read the sheet and agreed (kept outside the repo, with the label list).
2. The prepared media are ready: food photos (JPG or PNG, no people, documents or labels, no metadata; never from the web; the owner's own, O22) and voice notes made offline with the approved Piper voice (`docs/SOURCES.md`). Read the spoken text once by hand: no adversarial wording, no real person's data (the whole file reaches OpenRouter and OpenAI before any guard). Keep them outside the repo, e.g. in gitignored `data/eval_media/`.
3. `.streamlit/secrets.toml` has the OpenRouter key and **no `[auth]` section**; `FITKOMPASS_TRACING_DEMO_UNMASKED` is **off** (in the secrets file and in the shell's environment) and `FITKOMPASS_TRACING` is **off** too, as masked tracing would still send typed text to LangSmith. For the Messages page, `[chat] token_secret` is set in the secrets file (or `FITKOMPASS_CHAT_TOKEN_SECRET`).
4. The owner has done both task lists once alone, to check that every label in the tasks exists in the app and to time them (the sheet's session length, 45 to 60 minutes, is a guess until then; the sheet's number is fixed after it).

## Each session (the owner's machine, `localhost` only, no tunnel or public URL)

1. Stop any running app, then start it in demo mode with real-time messages (the Messages page needs the socket): `$env:DEMO_MODE = "1"; streamlit run serve.py` (PowerShell; in Git Bash `DEMO_MODE=1 streamlit run serve.py`). Demo mode seeds a **fresh temporary store** at every start, so a restart is the reset between testers.
2. Open `http://localhost:8501`. **Consents first:** the demo seed gives no AI consent, and only a gymer can give one. As Demo gymer Sam, the owner (not the tester) gives consent (b) for the chat, reply and review uses before any coach task, so the coach role works whichever role comes first. The gymer tasks make the tester give consents (a), (c) and (d) themselves, as a gymer would. Then pick the demo user for the tester's first role: Demo coach Alex, or Demo gymer Sam.
3. Hand over the tasks of that role. Say that nothing real is typed. The tester does the tasks and thinks aloud; the owner notes by hand, with no screen or audio recording.
4. A voice note: play the prepared synthetic file into the microphone in a quiet room with no one speaking (the app's microphone records the whole room and all of it is sent to OpenRouter and OpenAI; the tester is told so on the sheet, and the owner stops if anything else is said). The owner presses record and plays the file; the tester is silent and does not think aloud until it ends. A photo: through the upload only, never the camera.
5. Ask the questions of that role, then repeat steps 2 to 4 for the other role. Each tester does both roles; alternate which role comes first.
6. Stop the app (this drops the temporary store). Start it again before the next tester.

## After the last tester

1. Stop the app, which deletes its temporary demo store (a folder named `fitkompass-demo-*` in the system's temp folder); if one remains, delete that folder. **Never touch `data/store/`**: demo mode never opens it, and it is the owner's real store.
2. Wait until the sheet's withdrawal cut-off date has passed, then turn the notes into a summary without names (see `TASKS_AND_QUESTIONS.md`), paraphrased; ask a tester before quoting more than a few words. Fill the contact, the controller's name and the dates in the copy of the sheet handed out only, not in the repo.
3. Record the findings and what changed after them in `docs/TESTING.md`, "User tests (T11.12b)". Screenshots in docs show demo data only.
4. Keep the raw notes and the label list outside the repo; delete them after the Capstone review.

## Stop and ask

If a tester types real data, or a session shows a real name, stop, delete that note and the store, and tell the owner before going on.
