#!/usr/bin/env python3
"""Verifica end-to-end facoltativa contro un server MemoNote già avviato."""

import asyncio
import json
import logging
import os

from playwright.async_api import async_playwright


LOGGER = logging.getLogger("memonote.verify")
logging.basicConfig(level=logging.INFO, format="%(message)s")


async def verifica():
    url = os.environ.get("MEMONOTE_VERIFY_URL", "http://127.0.0.1:8877/")
    verify_url = url + ("&" if "?" in url else "?") + "debug=1"
    errori = []
    richieste_audio = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            storage_state={
                "cookies": [],
                "origins": [{
                    "origin": url.rstrip("/"),
                    "localStorage": [
                        {"name": "memonote.modalita", "value": "scrivi"},
                        {"name": "tema", "value": "scuro"},
                    ],
                }],
            },
        )
        pagina = await context.new_page()
        pagina.on("pageerror", lambda errore: errori.append(str(errore)))
        pagina.on(
            "response",
            lambda risposta: richieste_audio.append((risposta.url, risposta.status))
            if "/genera?" in risposta.url or "/voce.mp3" in risposta.url else None,
        )
        # "networkidle" non arriva mai: la pagina tiene aperto il polling.
        await pagina.goto(verify_url, wait_until="domcontentloaded")
        await pagina.locator("#testo").wait_for(state="visible")
        if not (await pagina.locator("#testo").input_value()).strip():
            pagina.once(
                "dialog",
                lambda dialogo: asyncio.create_task(dialogo.accept("Verifica modifica e tagli")),
            )
            await pagina.locator("#tb-nuovo-doc").click()
            await pagina.wait_for_function(
                "document.querySelector('#toolbar-titolo')?.textContent === 'Verifica modifica e tagli'"
            )
            await pagina.locator("#testo").fill(
                # Una frase sola: la divisione la fa il taglio manuale qui sotto,
                # altrimenti la modalità Testo separerebbe già le due frasi.
                "Prima parte della prova Seconda parte da ricordare."
            )
        await pagina.locator("#volume").wait_for(state="visible")
        await pagina.locator("#tb-memo").click()
        await pagina.locator("#memo-grid:not([hidden])").wait_for(timeout=10_000)
        await pagina.locator("#tb-voce").click()
        await pagina.locator("#regolazioni.aperta").wait_for(state="visible")
        voce_predefinita = await pagina.locator("#voce").input_value()
        assert voce_predefinita == "it-IT-IsabellaNeural", voce_predefinita
        assert await pagina.locator("#regolazioni #volume").count() == 0
        await pagina.screenshot(path="/tmp/memonote-voice-settings.png")
        await pagina.locator("#tb-voce").click()

        await pagina.locator("#memo-modifica").click()
        editor = pagina.locator("#memo-testo-editor")
        await editor.wait_for(state="visible")
        testo_iniziale = await editor.input_value()
        posizione_taglio = testo_iniziale.index(" Seconda")
        await editor.evaluate(
            "(elemento, posizione) => { elemento.focus(); elemento.setSelectionRange(posizione, posizione); }",
            posizione_taglio,
        )
        await pagina.locator("#memo-dividi").click()
        await pagina.wait_for_function(
            "document.querySelectorAll('[data-memo-unit]').length === 2"
        )
        await editor.fill("Prima parte modificata direttamente in alto.")
        await pagina.locator("#memo-salva-testo").click()
        await pagina.wait_for_function(
            "document.querySelector('#memo-stato')?.textContent.includes('Testo salvato')"
        )
        binder_salvato = await pagina.evaluate("async () => await (await fetch('/binder')).json()")
        binder_json = json.dumps(binder_salvato, ensure_ascii=False)
        assert "Prima parte modificata direttamente in alto." in binder_json
        assert "*" in binder_json
        await pagina.screenshot(path="/tmp/memonote-edit-cuts.png")
        await pagina.locator('[data-memo-unit="1"]').click()
        await pagina.locator("#memo-unisci-prima").click()
        await pagina.wait_for_function(
            "document.querySelectorAll('[data-memo-unit]').length === 1"
        )
        # Uscire dalla modifica: lì il player è disabilitato e il testo resta
        # sempre visibile, quindi il richiamo a testo nascosto non è verificabile.
        await pagina.locator("#memo-modifica").click()
        await pagina.wait_for_function("memoModificaAttiva === false")
        assert not await pagina.locator("#memo-play").is_disabled()

        pannelli = {
            "poetry": "#memo-poetry-new",
            "quran": "#memo-quran-variant",
            "text": "#memo-text-new",
            "scientific": "#memo-scientific-pause",
            "mathematics": "#memo-math-pause",
            "language": "#memo-language-variant",
            "custom": "#memo-custom-sequence",
        }
        for mode, controllo in pannelli.items():
            await pagina.locator(f'[data-learning-mode="{mode}"]').click()
            await pagina.locator(f'[data-learning-mode="{mode}"].attiva').wait_for()
            await pagina.locator(controllo).wait_for(state="visible")

        await pagina.locator('[data-learning-mode="poetry"]').click()
        await pagina.locator("#memo-poetry-new").fill("9")
        await pagina.locator("#memo-poetry-new").dispatch_event("change")
        assert await pagina.locator("#memo-poetry-new").input_value() == "9"
        await pagina.locator('[data-learning-mode="quran"]').click()
        await pagina.locator("#memo-quran-variant").select_option("custom")
        await pagina.locator("#memo-quran-ayah:not([disabled])").wait_for()
        await pagina.locator("#memo-quran-ayah").fill("5")
        await pagina.locator("#memo-quran-ayah").dispatch_event("change")
        assert not await pagina.locator("#memo-quran-ayah").is_disabled()
        await pagina.screenshot(path="/tmp/memonote-learning-modes.png")

        sequenze = await pagina.evaluate("""async () => {
          async function piano(mode, blocks, parameters = {}, start = 0) {
            const risposta = await fetch('/memo/piano', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ mode, blocks, parameters, start }),
            });
            if (!risposta.ok) throw new Error(await risposta.text());
            return (await risposta.json()).piano;
          }
          return {
            poetry: await piano('poetry', ['A','B','C','D'], {
              newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 0,
            }),
            quran: await piano('quran', ['A','B','C','D'], {
              variant: 'custom', ayahRepeats: 5, linkRepeats: 5, cumulativeRepeats: 5,
            }),
            scientific: await piano('scientific', ['A','B','C']),
            mathematics: await piano('mathematics', ['A','B','C','D','E']),
            language: await piano('language', ['Where are you going? || Dove stai andando? || Where is she going?']),
            fromSix: await piano('poetry', ['A','B','C','D','E','F','G','H'], {
              newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 0,
            }, 5),
            custom: await piano('custom', ['A','B','C'], {
              sequence: 'FULL A×3 B×3 AB×2 C×3 BC×2 ?ABC',
            }),
          };
        }""")
        assert [step["label"] for step in sequenze["poetry"]] == [
            "A", "B", "A+B", "C", "B+C", "A+B+C", "D", "C+D", "A+B+C+D",
        ]
        assert all(step["repetitions"] == 5 for step in sequenze["quran"])
        assert [step["phase"] for step in sequenze["mathematics"]] == [
            "worked_example", "step_prediction", "guided_practice",
            "reduced_guidance", "independent_practice", "mixed_problem",
        ]
        assert [step["phase"] for step in sequenze["language"]] == [
            "input", "input_with_text", "comprehension", "imitation",
            "retrieval", "output", "transfer",
        ]
        piano_da_sesta = [step["label"] for step in sequenze["fromSix"]]
        assert piano_da_sesta == ["F", "G", "F+G", "H", "G+H", "F+G+H"], piano_da_sesta
        assert all(min(step["blockIndexes"]) >= 5 for step in sequenze["fromSix"])
        piano_custom = [step["label"] for step in sequenze["custom"]]
        assert piano_custom == ["FULL", "A", "B", "A+B", "C", "B+C", "? A+B+C"], piano_custom
        assert [step["repetitions"] for step in sequenze["custom"]] == [1, 3, 3, 2, 3, 2, 1]

        # Transition training: "Difficile" su un collegamento inserisce il
        # rinforzo della sola coppia, senza tornare alla prima unità.
        rinforzo = await pagina.evaluate("""async () => {
          const risposta = await fetch('/memo/piano', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: 'poetry', blocks: ['Verso A','Verso B','Verso C'],
              parameters: { newBlockRepeats: 1, linkRepeats: 1, cumulativeRepeats: 1, fullTextRepeats: 0 } }),
          });
          const piano = (await risposta.json()).piano;
          window.__memoVerifyRinforzo = { state: memoState, session: memoSession };
          memoState = {
            corrente: 0, testoSorgente: 'Verso A',
            unita: ['Verso A','Verso B','Verso C'].map((testo) => ({ testo, ripetizioni: 0, padronanza: 0 })),
            impostazioni: normalizzaImpostazioniMemo({ contentMode: 'poetry', pausa: 0 }),
          };
          memoSession = nuovaMemoSession();
          memoSession.piano = piano;
          memoSession.indice = piano.findIndex((step) => step.label === 'B+C');
          memoSession.currentStep = piano[memoSession.indice];
          memoState.corrente = 2;
          await valutaMemo('difficile');
          return {
            etichette: memoSession.piano.map((step) => step.label),
            stato: memoSession.transizioni,
            debug: document.querySelector('#memo-debug-sequence').textContent,
          };
        }""")
        atteso_rinforzo = ["A", "B", "A+B", "C", "B+C", "B", "C", "B+C", "A+B+C"]
        assert rinforzo["etichette"] == atteso_rinforzo, rinforzo["etichette"]
        assert rinforzo["stato"] == {"B->C": "weak"}, rinforzo["stato"]
        assert "MODE: POETRY" in rinforzo["debug"], rinforzo["debug"]
        await pagina.screenshot(path="/tmp/memonote-transizione-debole.png")
        await pagina.evaluate("""() => {
          memoStop(true);
          memoState = window.__memoVerifyRinforzo.state;
          memoSession = window.__memoVerifyRinforzo.session;
          delete window.__memoVerifyRinforzo;
          renderMemo();
        }""")

        await pagina.locator('[data-learning-mode="scientific"]').click()
        await pagina.evaluate("async () => await costruisciPianoMemo()")
        await pagina.locator("#memo-debug:not([hidden])").wait_for()
        assert "MODE: SCIENTIFIC" in await pagina.locator("#memo-debug-sequence").text_content()

        richiamo = await pagina.evaluate("""async () => {
          const risposta = await fetch('/memo/piano', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: 'scientific', blocks: ['Concetto A'], parameters: { recallPause: 0 } }),
          });
          const piano = (await risposta.json()).piano;
          window.__memoVerifyOriginal = { state: memoState, session: memoSession };
          memoState = {
            corrente: 0, testoSorgente: 'Concetto A',
            unita: [{ testo: 'Concetto A', ripetizioni: 0, padronanza: 0 }],
            impostazioni: normalizzaImpostazioniMemo({
              contentMode: 'scientific', pausa: 0,
              modeParameters: { scientific: { recallPause: 0, askRelationships: true, includeApplication: true } },
            }),
          };
          memoSession = nuovaMemoSession();
          memoSession.piano = [piano.find((step) => step.type === 'recall')];
          memoSession.playing = true;
          await riproduciPassoMemo();
          return { waiting: memoSession.waitingForUser, hidden: document.querySelector('#memo-testo').textContent };
        }""")
        assert richiamo["waiting"] and "Testo nascosto" in richiamo["hidden"], richiamo
        await pagina.locator("#memo-continua").click()
        assert await pagina.locator("#memo-testo").text_content() == "Concetto A"
        await pagina.evaluate("""() => {
          memoStop(true);
          memoState = window.__memoVerifyOriginal.state;
          memoSession = window.__memoVerifyOriginal.session;
          delete window.__memoVerifyOriginal;
          renderMemo();
        }""")

        audio = await pagina.evaluate("""async () => {
          const parametri = new URLSearchParams({
            lingua: 'it', voce: document.querySelector('#voce').value,
            rate: '0', pitch: '0', genere: '90'
          });
          const risposta = await fetch('/genera?' + parametri, {
            method: 'POST', body: 'Verifica della nuova voce predefinita di MemoNote.'
          });
          const parole = await risposta.json();
          const file = await fetch('/voce.mp3?t=' + Date.now());
          const blob = await file.blob();
          return { stato: risposta.status, parole: parole.length, bytes: blob.size };
        }""")
        assert audio["stato"] == 200 and audio["parole"] > 0 and audio["bytes"] > 0, audio
        stato = "Sette motori, transizioni deboli, player, richiamo e voce verificati"
        unita = await pagina.locator("[data-memo-unit]").count()
        await browser.close()

    assert not errori, errori
    assert any("/genera?" in url_audio and stato_http == 200 for url_audio, stato_http in richieste_audio)
    assert any("/voce.mp3" in url_audio and stato_http == 200 for url_audio, stato_http in richieste_audio)
    LOGGER.info(json.dumps({
        "evento": "verifica_ui_completata",
        "stato": stato,
        "voce_predefinita": voce_predefinita,
        "unita": unita,
        "richieste_audio": richieste_audio,
        "audio": audio,
        "piano_da_unita_6": piano_da_sesta,
        "sequenze": {nome: len(piano) for nome, piano in sequenze.items()},
        "screenshot_impostazioni": "/tmp/memonote-voice-settings.png",
        "screenshot_modifica_tagli": "/tmp/memonote-edit-cuts.png",
        "screenshot_modalita": "/tmp/memonote-learning-modes.png",
        "screenshot_transizione": "/tmp/memonote-transizione-debole.png",
        "sequenza_custom": piano_custom,
        "rinforzo_transizione": rinforzo["etichette"],
        "stato_transizioni": rinforzo["stato"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(verifica())
