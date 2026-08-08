import json
import unittest
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import app


class MemoRepetitionTest(unittest.TestCase):
    def test_divisione_automatica_per_frasi_e_righe(self):
        testo = "Prima frase. Seconda frase!\nTerza unità senza punto"
        self.assertEqual(
            app.dividi_unita_memorepetition(testo, lunghezza_massima=20),
            ["Prima frase.", "Seconda frase!", "Terza unità senza punto"],
        )

    def test_divisione_personalizzata_con_asterisco(self):
        self.assertEqual(
            app.dividi_unita_memorepetition("Uno * Due parole * Tre", personalizzata=True),
            ["Uno", "Due parole", "Tre"],
        )

    def test_piano_cumulativo_rinforzato(self):
        self.assertEqual(
            app.crea_piano_memorepetition(3, "cumulativa", 2),
            [
                [0], [0],
                [0, 1], [0, 1], [1], [1],
                [0, 1, 2], [0, 1, 2], [2], [2],
            ],
        )

    def test_piano_cumulativo_parte_dall_unita_selezionata(self):
        self.assertEqual(
            app.crea_piano_memorepetition(8, "cumulativa", 1, corrente=5),
            [
                [5],
                [5, 6], [6],
                [5, 6, 7], [7],
            ],
        )

    def test_interfaccia_modulare_rispetta_la_porzione_scelta(self):
        # Il punto di partenza e la fine arrivano da porzioneMemo(), non più da
        # memoState.corrente da solo: senza una fine la sessione correrebbe
        # sempre fino all'ultima unità del documento.
        self.assertIn("start: porzione.da", app.PAGE)
        self.assertIn("end: porzione.a", app.PAGE)
        # Porzione parziale = niente passo «testo completo».
        self.assertIn("parametri.fullTextRepeats = 0", app.PAGE)
        self.assertIn('fetch("/memo/piano"', app.PAGE)

    def test_altri_piani(self):
        self.assertEqual(
            app.crea_piano_memorepetition(4, "scorrevole", 1, 1),
            [[1, 2], [2, 3]],
        )
        self.assertEqual(
            app.crea_piano_memorepetition(4, "mirata", 3, 2),
            [[2], [2], [2]],
        )
        self.assertEqual(
            app.crea_piano_memorepetition(4, "loop", 9, 2),
            [[2], [3]],
        )

    def test_interfaccia_contiene_scrittura_sei_motori_e_presentazione(self):
        self.assertIn('id="tb-scrivi"', app.PAGE)
        self.assertIn('id="tb-memo"', app.PAGE)
        self.assertIn('id="memo-registra"', app.PAGE)
        for mode in ("poetry", "quran", "text", "scientific", "mathematics", "language"):
            self.assertIn(f'data-learning-mode="{mode}"', app.PAGE)
            self.assertIn(f'data-mode-settings="{mode}"', app.PAGE)
        self.assertIn('value="normal"', app.PAGE)
        self.assertIn('value="loop"', app.PAGE)
        self.assertIn('value="sleep"', app.PAGE)
        self.assertIn('id="memo-visualizzazione"', app.PAGE)

    def test_nessuno_scheduling_nella_nuova_sessione(self):
        self.assertNotIn("prossimaRevisione = Date.now", app.PAGE)
        self.assertNotIn("const attese = [", app.PAGE)
        self.assertNotIn("SM-2", app.PAGE)
        self.assertNotIn("FSRS", app.PAGE)

    def test_debug_sequenza_e_risposta_attiva_sono_disponibili(self):
        self.assertIn('id="memo-debug-sequence"', app.PAGE)
        self.assertIn('id="memo-continua"', app.PAGE)
        self.assertIn("function aggiornaDebugMemo", app.PAGE)
        self.assertIn("function attendiRispostaMemo", app.PAGE)

    def test_rotella_voce_e_volume_separato(self):
        self.assertIn('id="tb-voce"', app.PAGE)
        self.assertIn("&#9881;</span> Voce", app.PAGE)
        posizione_volume = app.PAGE.index('id="volume"')
        posizione_popup = app.PAGE.index('id="regolazioni"')
        self.assertLess(posizione_volume, posizione_popup)
        popup = app.PAGE[posizione_popup:app.PAGE.index("<!-- LAYOUT -->", posizione_popup)]
        self.assertNotIn('id="volume"', popup)
        self.assertLess(posizione_popup, app.PAGE.index("<!-- LAYOUT -->"))

    def test_voce_predefinita_e_isabella_rallentata(self):
        self.assertEqual(app.VOCI["it"][0]["id"], "it-IT-IsabellaNeural")
        self.assertIn('it: "it-IT-IsabellaNeural"', app.PAGE)
        # Letta un po' più lenta: sui testi da memorizzare suona meno meccanica.
        self.assertIn('id="rate" min="-50" max="100" step="5" value="-10"', app.PAGE)

    def test_modifica_e_tagli_sono_nel_player_principale(self):
        player = app.PAGE[
            app.PAGE.index('<section class="memo-card memo-player">'):
            app.PAGE.index('<aside class="memo-card memo-laterale">')
        ]
        for controllo in (
            'id="memo-testo-editor"',
            'id="memo-dividi"',
            'id="memo-unisci-prima"',
            'id="memo-unisci-dopo"',
            'id="memo-salva-testo"',
        ):
            self.assertIn(controllo, player)
        self.assertLess(player.index('id="memo-dividi"'), player.index('id="memo-testo-editor"'))

    def test_salvataggi_binder_concorrenti_restano_validi(self):
        with tempfile.TemporaryDirectory() as directory:
            percorso = Path(directory) / "binder.json"
            with patch.object(app, "BINDER_JSON", percorso):
                with ThreadPoolExecutor(max_workers=6) as executor:
                    list(executor.map(
                        lambda indice: app.scrivi_binder({"items": [], "attivo": indice}),
                        range(20),
                    ))
            risultato = json.loads(percorso.read_text(encoding="utf-8"))
            self.assertIn(risultato["attivo"], range(20))
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_endpoint_prepara_restituisce_unita_e_piano(self):
        class RichiestaFinta:
            path = "/memo/prepara?taglio=personalizzata&modalita=mirata&ripetizioni=2&corrente=1"

            def _leggi_body(self):
                return "Uno*Due*Tre"

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 200)
        self.assertEqual(richiesta.risultato["unita"], ["Uno", "Due", "Tre"])
        self.assertEqual(richiesta.risultato["piano"], [[1], [1]])


class SalvataggioAudioAtomicoTest(unittest.IsolatedAsyncioTestCase):
    async def test_sostituisce_audio_solo_dopo_generazione_completa(self):
        class ComunicazioneFinta:
            def __init__(self, *args, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": b"ID3-audio-valido"}
                yield {"type": "WordBoundary", "offset": 1_000_000, "duration": 500_000, "text": "Ciao"}

        with tempfile.TemporaryDirectory() as directory:
            percorso = Path(directory) / "voce.mp3"
            percorso.write_bytes(b"audio-precedente")
            with patch.object(app.edge_tts, "Communicate", ComunicazioneFinta):
                parole = await app.genera_con_tempi("Ciao", "voce", percorso, "+0%", "+0Hz")
            self.assertEqual(percorso.read_bytes(), b"ID3-audio-valido")
            self.assertEqual(parole[0]["testo"], "Ciao")

    async def test_un_errore_non_tronca_audio_precedente(self):
        class ComunicazioneInterrotta:
            def __init__(self, *args, **kwargs):
                pass

            async def stream(self):
                yield {"type": "audio", "data": b"parziale"}
                raise RuntimeError("connessione interrotta")

        with tempfile.TemporaryDirectory() as directory:
            percorso = Path(directory) / "voce.mp3"
            percorso.write_bytes(b"audio-precedente")
            with patch.object(app.edge_tts, "Communicate", ComunicazioneInterrotta):
                with self.assertRaisesRegex(RuntimeError, "connessione interrotta"):
                    await app.genera_con_tempi("Ciao", "voce", percorso, "+0%", "+0Hz")
            self.assertEqual(percorso.read_bytes(), b"audio-precedente")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
