"""L'archivio è l'unica cartella che l'utente non può permettersi di perdere."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class PercorsoRegistrazioneTest(unittest.TestCase):
    def test_id_valido_diventa_file_nella_cartella(self):
        percorso = app.percorso_registrazione("a1b2C3-_")
        self.assertEqual(percorso.parent, app.REGISTRAZIONI_DIR)
        self.assertEqual(percorso.name, "a1b2C3-_.webm")

    def test_id_pericoloso_viene_rifiutato(self):
        for cattivo in ("../fuori", "/etc/passwd", "a/b", "", None, "a" * 65, "no.dots"):
            self.assertIsNone(app.percorso_registrazione(cattivo), cattivo)


class ArchivioTest(unittest.TestCase):
    def test_scelta_salvata_e_dati_vecchi_copiati_non_spostati(self):
        with tempfile.TemporaryDirectory() as temporanea:
            radice = Path(temporanea)
            vecchia = radice / "vecchia"
            vecchia.mkdir()
            binder_vecchio = vecchia / "binder.json"
            binder_vecchio.write_text('{"items": [{"nome": "Mio testo"}]}', encoding="utf-8")
            nuova = radice / "Documenti" / "MemoNote"
            config = radice / "config.json"

            with patch.object(app, "DATA_DIR", vecchia), \
                 patch.object(app, "CONFIG_JSON", config):
                app.usa_archivio(nuova)
                try:
                    self.assertTrue((nuova / "binder.json").exists())
                    self.assertTrue((nuova / "registrazioni").is_dir())
                    # L'originale resta dov'era: la copia non è uno spostamento.
                    self.assertTrue(binder_vecchio.exists())
                    self.assertIn("Mio testo", (nuova / "binder.json").read_text(encoding="utf-8"))
                    self.assertEqual(json.loads(config.read_text())["archivio"], str(nuova))
                    self.assertEqual(app.BINDER_JSON, nuova / "binder.json")
                finally:
                    app.usa_archivio(vecchia, ricorda=False)

    def test_binder_esistente_nella_nuova_cartella_non_viene_sovrascritto(self):
        with tempfile.TemporaryDirectory() as temporanea:
            radice = Path(temporanea)
            vecchia = radice / "vecchia"
            vecchia.mkdir()
            (vecchia / "binder.json").write_text('{"items": ["vecchio"]}', encoding="utf-8")
            nuova = radice / "nuova"
            nuova.mkdir()
            (nuova / "binder.json").write_text('{"items": ["gia qui"]}', encoding="utf-8")

            with patch.object(app, "DATA_DIR", vecchia), \
                 patch.object(app, "CONFIG_JSON", radice / "config.json"):
                app.usa_archivio(nuova, ricorda=False)
                try:
                    self.assertIn("gia qui", (nuova / "binder.json").read_text(encoding="utf-8"))
                finally:
                    app.usa_archivio(vecchia, ricorda=False)

    def test_senza_scelta_i_dati_restano_dove_erano(self):
        with tempfile.TemporaryDirectory() as temporanea:
            with patch.object(app, "CONFIG_JSON", Path(temporanea) / "assente.json"):
                self.assertFalse(app.archivio_confermato())

    def test_endpoint_archivio_dice_dove_sono_i_dati(self):
        class RichiestaFinta:
            path = "/archivio"

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                return dati

        richiesta = RichiestaFinta()
        app.Handler.do_GET(richiesta)
        self.assertEqual(richiesta.risultato["cartella"], str(app.ARCHIVIO_DIR))
        self.assertIn("confermato", richiesta.risultato)


class FinestraFinta:
    """Sostituisce la finestra pywebview: il dialogo nativo non gira senza GUI."""

    def __init__(self, scelta=None, esplode=False):
        self.scelta = scelta
        self.esplode = esplode
        self.chiamate = 0
        self.js = []

    def create_file_dialog(self, *_, **__):
        self.chiamate += 1
        if self.esplode:
            raise RuntimeError("dialogo non disponibile")
        return self.scelta

    def evaluate_js(self, codice):
        self.js.append(codice)


class PrimoAvvioTest(unittest.TestCase):
    def _prova(self, finestra, predefinito, confermato=False):
        with tempfile.TemporaryDirectory() as temporanea:
            radice = Path(temporanea)
            vecchia = radice / "vecchia"
            vecchia.mkdir()
            config = radice / "config.json"
            if confermato:
                config.write_text(json.dumps({"archivio": str(radice / "gia-scelta")}))
            with patch.object(app, "DATA_DIR", vecchia), \
                 patch.object(app, "CONFIG_JSON", config), \
                 patch.object(app, "ARCHIVIO_PREDEFINITO", radice / predefinito), \
                 patch.dict("os.environ", {"MEMONOTE_ARCHIVIO_DIR": ""}, clear=False):
                del os.environ["MEMONOTE_ARCHIVIO_DIR"]
                try:
                    app.chiedi_cartella_archivio(finestra)
                    return app.ARCHIVIO_DIR, radice
                finally:
                    app.usa_archivio(vecchia, ricorda=False)

    def test_scelta_dentro_documenti_crea_una_sottocartella_dedicata(self):
        with tempfile.TemporaryDirectory() as documenti:
            finestra = FinestraFinta(scelta=(documenti,))
            cartella, _ = self._prova(finestra, "default")
            self.assertEqual(cartella, Path(documenti) / app.APP_NAME)
            self.assertTrue(cartella.is_dir())
            self.assertEqual(finestra.js, ["location.reload()"])

    def test_cartella_gia_chiamata_memonote_non_viene_annidata(self):
        with tempfile.TemporaryDirectory() as temporanea:
            scelta = Path(temporanea) / app.APP_NAME
            scelta.mkdir()
            cartella, _ = self._prova(FinestraFinta(scelta=(str(scelta),)), "default")
            self.assertEqual(cartella, scelta)

    def test_annullare_usa_il_percorso_predefinito(self):
        cartella, radice = self._prova(FinestraFinta(scelta=None), "default")
        self.assertEqual(cartella.name, "default")

    def test_dialogo_rotto_non_blocca_l_avvio(self):
        finestra = FinestraFinta(esplode=True)
        # Il fallimento è voluto: non deve finire nel log vero dell'utente.
        with patch.object(app.LOGGER, "exception"):
            cartella, _ = self._prova(finestra, "default")
        self.assertEqual(cartella.name, "default")
        self.assertEqual(finestra.chiamate, 1)

    def test_chi_ha_gia_scelto_non_viene_piu_interrogato(self):
        finestra = FinestraFinta(scelta=("/mai/usata",))
        cartella, radice = self._prova(finestra, "default", confermato=True)
        self.assertEqual(finestra.chiamate, 0)
        self.assertEqual(cartella, radice / "gia-scelta")


class OrigineTest(unittest.TestCase):
    """Un sito aperto nel browser non deve poter riscrivere il Binder."""

    def _richiesta(self, origine, ospite=None):
        class RichiestaFinta:
            path = "/binder"
            headers = {
                **({"Origin": origine} if origine else {}),
                **({"Host": ospite} if ospite else {}),
            }

            def _leggi_body(self):
                return "{}"

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

        return RichiestaFinta()

    def test_origine_esterna_rifiutata(self):
        richiesta = self._richiesta("https://sito-malevolo.example")
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 403)

    def test_origine_esterna_rifiutata_anche_col_server_in_rete(self):
        richiesta = self._richiesta("https://sito-malevolo.example", ospite="192.168.1.5:8877")
        app.Handler.do_POST(richiesta)
        self.assertEqual(richiesta.stato_http, 403)

    def test_telefono_in_rete_locale_accettato(self):
        """Aprendo l'app dal telefono, Origin e Host coincidono."""
        richiesta = self._richiesta("http://192.168.1.5:8877", ospite="192.168.1.5:8877")
        self.assertFalse(app.origine_estranea(richiesta))

    def test_origine_locale_accettata(self):
        for origine in (
            None,
            f"http://127.0.0.1:{app.PORTA_LOCALE}",
            f"http://localhost:{app.PORTA_LOCALE}",
        ):
            richiesta = self._richiesta(origine)
            self.assertFalse(
                app.origine_estranea(richiesta), origine or "senza Origin"
            )


class RegistrazioniSuDiscoTest(unittest.TestCase):
    def test_info_non_scarica_l_audio(self):
        class RichiestaFinta:
            path = "/registrazione?id=doc1&info=1"

            def _scrivi_json(self, dati, stato_http=200):
                self.risultato = dati
                self.stato_http = stato_http
                return dati

            def _serve_file(self, percorso, tipo="audio/mpeg"):
                raise AssertionError("info=1 non deve servire il file")

        with tempfile.TemporaryDirectory() as temporanea:
            with patch.object(app, "REGISTRAZIONI_DIR", Path(temporanea)):
                richiesta = RichiestaFinta()
                app.Handler.do_GET(richiesta)
                self.assertEqual(richiesta.risultato, {"esiste": False, "bytes": 0})

                app.percorso_registrazione("doc1").write_bytes(b"1234567890")
                richiesta = RichiestaFinta()
                app.Handler.do_GET(richiesta)
                self.assertEqual(richiesta.risultato, {"esiste": True, "bytes": 10})


    def test_salva_rileggi_elimina(self):
        with tempfile.TemporaryDirectory() as temporanea:
            with patch.object(app, "REGISTRAZIONI_DIR", Path(temporanea)):
                percorso = app.percorso_registrazione("doc1")
                percorso.write_bytes(b"audio finto")
                self.assertEqual(percorso.read_bytes(), b"audio finto")
                percorso.unlink(missing_ok=True)
                self.assertFalse(percorso.exists())

    def test_voce_personale_vale_anche_in_modalita_personalizzata(self):
        """Personalizzato produce gli stessi passi verbatim di Poesia."""
        self.assertIn(
            'const MEMO_MODI_VOCE_PERSONALE = ["poetry", "quran", "text", "custom"]',
            app.PAGE,
        )
        self.assertIn("MEMO_MODI_VOCE_PERSONALE.includes", app.PAGE)

    def test_pagina_usa_i_file_e_non_piu_indexeddb_per_salvare(self):
        self.assertIn("/registrazione?id=", app.PAGE)
        self.assertIn("mostraCartellaArchivio", app.PAGE)
        # IndexedDB resta solo per recuperare le registrazioni vecchie.
        self.assertIn("leggiRegistrazioneIndexedDB", app.PAGE)
        self.assertNotIn('objectStore("registrazioni").put', app.PAGE)


if __name__ == "__main__":
    unittest.main()
